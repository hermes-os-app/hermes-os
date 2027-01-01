"""BenchmarkEngine: one run at a time, a run_id returned immediately while
the run proceeds on its own thread, cancel actually reaching a running
run across that thread boundary, and history/compare delegating to the
store untouched. The runner itself is faked here — this is the
engine's own concurrency/lifecycle contract, not the run loop (see
test_benchmark_suite_runner.py for that).
"""
from __future__ import annotations

import asyncio
import time

import pytest

from backend.benchmark_suite import engine as engine_module
from backend.benchmark_suite.engine import BenchmarkAlreadyRunningError, BenchmarkEngine
from backend.benchmark_suite.schema import Mode, Role
from backend.benchmark_suite.store import BenchmarkStore
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def store(tmp_path):
    db_engine = make_engine(str(tmp_path / "bench.db"))
    init_db(db_engine)
    return BenchmarkStore(make_session_factory(db_engine))


class _FakeRunner:
    """Waits for `release` (or cancellation) before finishing — lets tests
    control exactly when a run "completes" without any real inference."""

    def __init__(self, store) -> None:
        self.store = store

    async def run(self, config, tasks, *, cancel_event, on_event):
        self.store.create_run(config, hardware={})
        on_event("benchmark.started", {"run_id": config.run_id})
        while not cancel_event.is_set():
            await asyncio.sleep(0.01)
            if getattr(config, "_release", False):
                break
        status = "cancelled" if cancel_event.is_set() else "completed"
        self.store.finish_run(config.run_id, status=status, summary=None)


@pytest.fixture(autouse=True)
def _fake_runner(monkeypatch):
    monkeypatch.setattr(engine_module, "BenchmarkRunner", _FakeRunner)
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


def test_start_returns_a_run_id_immediately(store):
    engine = BenchmarkEngine(store)
    run_id = engine.start(role=Role.STANDARD, mode=Mode.QUICK, model="ornith-1.5-9b-192k")
    assert run_id.startswith("bench_")
    _wait_until(lambda: engine.active() is not None)


def test_a_second_start_is_refused_while_one_is_running(store):
    engine = BenchmarkEngine(store)
    engine.start(role=Role.STANDARD, mode=Mode.QUICK, model="ornith-1.5-9b-192k")
    _wait_until(lambda: engine.active() is not None)

    with pytest.raises(BenchmarkAlreadyRunningError):
        engine.start(role=Role.CODE, mode=Mode.QUICK, model="gpt-oss-20b-128k")

    engine.cancel(engine.active()["run_id"])


def test_a_new_run_is_accepted_after_the_previous_one_finishes(store):
    engine = BenchmarkEngine(store)
    first = engine.start(role=Role.STANDARD, mode=Mode.QUICK, model="ornith-1.5-9b-192k")
    _wait_until(lambda: engine.active() is not None)
    assert engine.cancel(first) is True
    _wait_until(lambda: engine.active() is None)

    second = engine.start(role=Role.CODE, mode=Mode.QUICK, model="gpt-oss-20b-128k")
    assert second != first
    _wait_until(lambda: engine.active() is not None)
    engine.cancel(second)


def test_cancel_reaches_the_run_across_the_thread_boundary(store):
    engine = BenchmarkEngine(store)
    run_id = engine.start(role=Role.STANDARD, mode=Mode.QUICK, model="ornith-1.5-9b-192k")
    _wait_until(lambda: engine.active() is not None)

    assert engine.cancel(run_id) is True
    _wait_until(lambda: engine.get_run(run_id) is not None
               and engine.get_run(run_id)["status"] == "cancelled")


def test_cancel_of_an_unknown_run_id_returns_false(store):
    engine = BenchmarkEngine(store)
    assert engine.cancel("not-a-real-run") is False


def test_history_and_compare_delegate_to_the_store(store):
    engine = BenchmarkEngine(store)
    run_id = engine.start(role=Role.STANDARD, mode=Mode.QUICK, model="ornith-1.5-9b-192k")
    _wait_until(lambda: engine.active() is not None)
    engine.cancel(run_id)
    _wait_until(lambda: engine.active() is None)

    history = engine.history()
    assert any(r["run_id"] == run_id for r in history)

    comparison = engine.compare([run_id])
    assert comparison["runs"][0]["run_id"] == run_id


def test_a_finished_run_feeds_the_catalogue(store, monkeypatch):
    """`_feed_catalogue` (2026-10-09) — the Catalogue mesuré's only writer
    before this was the test suite itself. One run, one call, same best
    -effort discipline as `_feed_model_intelligence` right above it."""
    appels = []
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.verser_run",
        lambda run_id, **kw: appels.append(run_id))

    engine = BenchmarkEngine(store)
    run_id = engine.start(role=Role.CODE, mode=Mode.QUICK, model="gpt-oss-20b-128k")
    _wait_until(lambda: engine.active() is not None)
    engine.cancel(run_id)
    _wait_until(lambda: engine.active() is None)

    assert appels == [run_id]


def test_catalogue_feed_failure_does_not_break_the_engine(store, monkeypatch):
    def _explose(run_id, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.verser_run", _explose)

    engine = BenchmarkEngine(store)
    run_id = engine.start(role=Role.CODE, mode=Mode.QUICK, model="gpt-oss-20b-128k")
    _wait_until(lambda: engine.active() is not None)
    engine.cancel(run_id)
    _wait_until(lambda: engine.active() is None)

    assert store.get_run(run_id)["status"] == "cancelled"


def test_startup_marks_orphaned_running_rows_interrupted(store):
    from backend.benchmark_suite.schema import InferenceProfile, RunConfig

    config = RunConfig(
        run_id="orphan", role=Role.STANDARD, mode=Mode.QUICK,
        profile=InferenceProfile(model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=8192),
    )
    store.create_run(config, hardware={})

    BenchmarkEngine(store)  # simulates a fresh process starting up

    assert store.get_run("orphan")["status"] == "interrupted"
