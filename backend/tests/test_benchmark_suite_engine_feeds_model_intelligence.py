"""The real Phase 4 pipeline: Benchmark Suite -> Model Evidence -> Model
Intelligence, wired automatically the moment a run completes — not just
reachable on request. Uses the same _FakeRunner pattern as
test_benchmark_suite_engine.py, but lets it produce a real summary so
evidence_for() actually finds something to ingest.
"""
from __future__ import annotations

import time

import pytest

from backend.benchmark_suite import engine as engine_module
from backend.benchmark_suite.engine import BenchmarkEngine
from backend.benchmark_suite.schema import (
    Mode, Role, TaskOutcome, TaskResult, TaskSpec, TelemetrySample,
)
from backend.benchmark_suite.scoring import score_run
from backend.benchmark_suite.store import BenchmarkStore
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.model_intelligence import routes as mi_routes
from backend.model_intelligence.performance_analyzer import PerformanceAnalyzer


@pytest.fixture
def store(tmp_path):
    db_engine = make_engine(str(tmp_path / "bench.db"))
    init_db(db_engine)
    return BenchmarkStore(make_session_factory(db_engine))


@pytest.fixture
def analyzer(monkeypatch):
    fresh = PerformanceAnalyzer()
    monkeypatch.setattr(mi_routes, "_get_analyzer", lambda: fresh)
    return fresh


class _RealSummaryRunner:
    def __init__(self, store) -> None:
        self.store = store

    async def run(self, config, tasks, *, cancel_event, on_event):
        self.store.create_run(config, hardware={})
        task = TaskSpec(id="t1", role=config.role, step=1, title="t", category="c",
                        quick=True, validator="exact_match", expected="ok")
        result = TaskResult(
            task=task, outcome=TaskOutcome.OK, score=1.0, passed=True,
            output_text="ok", telemetry=TelemetrySample(duration_s=1.0, generation_tokens_per_s=30.0),
            started_at=1.0, finished_at=2.0,
        )
        self.store.record_task_result(config.run_id, result)
        summary = score_run(config.run_id, [result])
        self.store.finish_run(config.run_id, status="completed", summary=summary)


@pytest.fixture(autouse=True)
def _fake_runner(monkeypatch):
    monkeypatch.setattr(engine_module, "BenchmarkRunner", _RealSummaryRunner)
    monkeypatch.setattr(
        "backend.benchmark_suite.registry.select_tasks", lambda role, quick: [])
    monkeypatch.setattr(
        "backend.benchmark_suite.registry.task_set_hash", lambda role: "hash1")


def _wait_until(predicate, timeout_s: float = 3.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition never became true")


def test_a_completed_run_reaches_the_shared_analyzer(store, analyzer):
    bench_engine = BenchmarkEngine(store)

    run_id = bench_engine.start(role=Role.CODE, mode=Mode.QUICK, model="gpt-oss-20b-128k")

    _wait_until(lambda: store.get_run(run_id) is not None
                and store.get_run(run_id)["status"] == "completed")
    _wait_until(lambda: analyzer.get_benchmark_summary("gpt-oss-20b-128k")["count"] > 0)

    summary = analyzer.get_benchmark_summary("gpt-oss-20b-128k")
    assert summary["count"] == 1
    assert summary["avg_quality"] == pytest.approx(1.0)
