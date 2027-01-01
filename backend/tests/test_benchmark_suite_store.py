"""BenchmarkStore: a run and its task-level audit trail must survive a
process restart, an interrupted run must keep whatever it already
measured, and two runs of the same config must be flagged comparable (or
not) on the evidence of their task_set_hash — never assumed.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite.schema import (
    InferenceProfile, Mode, Role, RunConfig, TaskOutcome, TaskResult,
    TaskSpec, TelemetrySample,
)
from backend.benchmark_suite.scoring import score_run
from backend.benchmark_suite.store import BenchmarkStore, new_run_id
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def db(tmp_path):
    engine = make_engine(str(tmp_path / "bench.db"))
    init_db(engine)
    return make_session_factory(engine)


@pytest.fixture
def store(db):
    return BenchmarkStore(db)


def _config(run_id: str = "r1", task_set_hash: str = "hash1") -> RunConfig:
    return RunConfig(
        run_id=run_id, role=Role.STANDARD, mode=Mode.QUICK,
        profile=InferenceProfile(model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=65536),
        task_set_hash=task_set_hash, runtime="llamacpp",
    )


def _task(task_id: str = "t1", step: int = 1) -> TaskSpec:
    return TaskSpec(id=task_id, role=Role.STANDARD, step=step, title="t",
                    category="c", quick=True, validator="exact_match",
                    expected="paris")


def _result(task: TaskSpec, score: float = 1.0) -> TaskResult:
    return TaskResult(
        task=task, outcome=TaskOutcome.OK, score=score, passed=score >= 0.999,
        output_text="paris", detail={"got": "paris"},
        telemetry=TelemetrySample(duration_s=1.2, output_tokens=3),
        started_at=1.0, finished_at=2.2,
    )


def test_a_run_and_its_tasks_survive_a_restart(store, db):
    config = _config()
    store.create_run(config, hardware={"gpu": "RX 6800"})
    task = _task()
    store.record_task_result(config.run_id, _result(task))
    summary = score_run(config.run_id, [_result(task)])
    store.finish_run(config.run_id, status="completed", summary=summary)

    reloaded = BenchmarkStore(db)  # a second store on the same db = a restart
    run = reloaded.get_run(config.run_id)
    tasks = reloaded.get_task_results(config.run_id)

    assert run is not None
    assert run["status"] == "completed"
    assert run["scores"]["global_pct"] == 100.0
    assert len(tasks) == 1
    assert tasks[0]["output"] == "paris"
    assert tasks[0]["score"] == 1.0


def test_task_results_are_written_immediately_not_batched_at_the_end(store):
    """An interrupted run must keep whatever it already measured — the
    same lesson agentic_probe's module docstring names for a lost
    benchmark run."""
    config = _config()
    store.create_run(config, hardware={})
    store.record_task_result(config.run_id, _result(_task("t1", 1)))
    store.record_task_result(config.run_id, _result(_task("t2", 2)))
    # No finish_run call — the run "crashes" here.

    tasks = store.get_task_results(config.run_id)
    run = store.get_run(config.run_id)

    assert len(tasks) == 2
    assert run["status"] == "running"


def test_mark_interrupted_runs_flags_orphaned_running_rows(store, db):
    config = _config()
    store.create_run(config, hardware={})

    count = BenchmarkStore(db).mark_interrupted_runs()

    assert count == 1
    assert store.get_run(config.run_id)["status"] == "interrupted"


def test_mark_interrupted_runs_does_not_touch_completed_runs(store):
    config = _config()
    store.create_run(config, hardware={})
    store.finish_run(config.run_id, status="completed", summary=None)

    count = store.mark_interrupted_runs()

    assert count == 0
    assert store.get_run(config.run_id)["status"] == "completed"


def test_history_filters_by_role_model_and_mode(store):
    store.create_run(_config("r1"), hardware={})
    other = RunConfig(
        run_id="r2", role=Role.CODE, mode=Mode.FULL,
        profile=InferenceProfile(model="gpt-oss-20b-128k", role=Role.CODE, num_ctx=65536),
        task_set_hash="hash2", runtime="llamacpp",
    )
    store.create_run(other, hardware={})

    assert {r["run_id"] for r in store.history()} == {"r1", "r2"}
    assert {r["run_id"] for r in store.history(role="code")} == {"r2"}
    assert {r["run_id"] for r in store.history(model="ornith-1.5-9b-192k")} == {"r1"}
    assert {r["run_id"] for r in store.history(mode="full")} == {"r2"}


def test_compare_flags_incomparable_task_sets(store):
    store.create_run(_config("r1", task_set_hash="hashA"), hardware={})
    store.create_run(_config("r2", task_set_hash="hashB"), hardware={})

    result = store.compare(["r1", "r2"])

    assert result["comparable"] is False
    assert result["warning"] is not None


def test_compare_accepts_the_same_task_set(store):
    store.create_run(_config("r1", task_set_hash="hashA"), hardware={})
    store.create_run(_config("r2", task_set_hash="hashA"), hardware={})

    result = store.compare(["r1", "r2"])

    assert result["comparable"] is True
    assert result["warning"] is None


def test_compare_reports_missing_runs(store):
    store.create_run(_config("r1"), hardware={})

    result = store.compare(["r1", "does-not-exist"])

    assert result["missing"] == ["does-not-exist"]
    assert len(result["runs"]) == 1


def test_new_run_id_is_unique():
    assert new_run_id() != new_run_id()
