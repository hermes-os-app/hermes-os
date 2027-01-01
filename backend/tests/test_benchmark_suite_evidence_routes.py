"""Evidence/qualification/compare-candidate route handlers — real store,
fake engine wrapper (same "monkeypatch get_benchmark_engine" pattern as
test_benchmark_suite_routes.py), so these tests catch a stale-global-store
regression the way test_benchmark_suite_routes.py's fixture would have.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite import routes
from backend.benchmark_suite.schema import (
    InferenceProfile, Mode, Role, RunConfig, TaskOutcome, TaskResult,
    TaskSpec, TelemetrySample,
)
from backend.benchmark_suite.scoring import score_run
from backend.benchmark_suite.store import BenchmarkStore, new_run_id
from backend.memory.db import init_db, make_engine, make_session_factory


class _EngineWithRealStore:
    def __init__(self, store: BenchmarkStore) -> None:
        self._store = store


@pytest.fixture
def store(tmp_path):
    engine = make_engine(str(tmp_path / "bench.db"))
    init_db(engine)
    return BenchmarkStore(make_session_factory(engine))


@pytest.fixture(autouse=True)
def _wire_engine(monkeypatch, store):
    monkeypatch.setattr(routes, "get_benchmark_engine", lambda: _EngineWithRealStore(store))
    return store


def _completed_run(store: BenchmarkStore, *, model: str, role: Role,
                    task_set_hash: str = "hash1", quality: float = 1.0) -> None:
    run_id = new_run_id()
    config = RunConfig(
        run_id=run_id, role=role, mode=Mode.QUICK,
        profile=InferenceProfile(model=model, role=role, num_ctx=65536),
        task_set_hash=task_set_hash, runtime="llamacpp",
    )
    store.create_run(config, hardware={})
    task = TaskSpec(id="t1", role=role, step=1, title="t", category="c",
                    quick=True, validator="exact_match", expected="ok")
    result = TaskResult(task=task, outcome=TaskOutcome.OK, score=quality, passed=quality >= 0.999,
                        output_text="ok", telemetry=TelemetrySample(duration_s=1.0),
                        started_at=1.0, finished_at=2.0)
    store.record_task_result(run_id, result)
    store.finish_run(run_id, status="completed", summary=score_run(run_id, [result]))


def test_get_evidence_not_measured_returns_none_not_an_error():
    result = routes.handle_get_evidence("ghost", "code")

    assert result["success"] is True
    assert result["evidence"] is None


def test_get_evidence_returns_the_real_run(store):
    _completed_run(store, model="gpt-oss-20b-128k", role=Role.CODE)

    result = routes.handle_get_evidence("gpt-oss-20b-128k", "code")

    assert result["evidence"]["model"] == "gpt-oss-20b-128k"
    assert result["evidence"]["qualification_status"] == "measured"


def test_get_qualification_reflects_gates(store):
    _completed_run(store, model="gpt-oss-20b-128k", role=Role.CODE, quality=1.0)

    result = routes.handle_get_qualification("gpt-oss-20b-128k", "code")

    assert result["qualification"]["status"] == "qualified"


def test_get_qualification_not_measured_for_unknown_model():
    result = routes.handle_get_qualification("ghost", "code")

    assert result["qualification"]["status"] == "not_measured"


def test_compare_candidate_route_end_to_end(store):
    _completed_run(store, model="incumbent", role=Role.CODE, quality=1.0)
    _completed_run(store, model="candidate", role=Role.CODE, quality=1.0)

    result = routes.handle_get_compare_candidate("candidate", "incumbent", "code")

    assert result["comparable"] is True
    assert result["candidate"]["status"] == "qualified"
    assert result["incumbent"]["status"] == "qualified"
    assert result["recommended"] is None  # both qualified — no leaderboard


def test_get_evidence_list_scoped_to_role(store):
    _completed_run(store, model="a", role=Role.CODE)
    _completed_run(store, model="b", role=Role.REASONING)

    result = routes.handle_get_evidence_list("code")

    assert {e["model"] for e in result["evidence"]} == {"a"}
