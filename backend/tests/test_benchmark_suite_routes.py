"""routes.py handlers — thin delegation to BenchmarkEngine, tested
against a fake engine so these tests exercise translation to/from HTTP
shapes, not the engine's own logic (covered in test_benchmark_suite_engine.py).
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite import routes
from backend.benchmark_suite.engine import BenchmarkAlreadyRunningError


class _FakeEngine:
    def __init__(self) -> None:
        self.started: list[dict] = []
        self.cancelled: list[str] = []
        self._raise_on_start: Exception | None = None

    def roles(self):
        return [{"role": "standard", "task_count": 32}]

    def start(self, **kwargs):
        if self._raise_on_start:
            raise self._raise_on_start
        self.started.append(kwargs)
        return "bench_abc123"

    def active(self):
        return {"run_id": "bench_abc123"}

    def cancel(self, run_id):
        self.cancelled.append(run_id)
        return run_id == "bench_abc123"

    def history(self, **kwargs):
        return [{"run_id": "bench_abc123", **kwargs}]

    def get_run(self, run_id):
        return {"run_id": run_id} if run_id == "bench_abc123" else None

    def get_tasks(self, run_id):
        return [{"task_id": "t1"}]

    def compare(self, run_ids):
        return {"runs": [{"run_id": r} for r in run_ids], "missing": [], "comparable": True}


@pytest.fixture(autouse=True)
def _fake_engine(monkeypatch):
    fake = _FakeEngine()
    monkeypatch.setattr(routes, "get_benchmark_engine", lambda: fake)
    return fake


def test_get_roles_returns_the_engine_catalogue():
    result = routes.handle_get_roles()
    assert result["success"] is True
    assert result["roles"][0]["role"] == "standard"


def test_post_run_starts_and_returns_the_run_id(_fake_engine):
    result = routes.handle_post_run("standard", "quick", "ornith-1.5-9b-192k")
    assert result == {"success": True, "run_id": "bench_abc123"}
    assert _fake_engine.started[0]["model"] == "ornith-1.5-9b-192k"


def test_post_run_rejects_an_unknown_role():
    result = routes.handle_post_run("not-a-role", "quick", "m")
    assert result["success"] is False
    assert "unknown role" in result["error"]


def test_post_run_surfaces_already_running_as_a_failure_not_an_exception(_fake_engine):
    _fake_engine._raise_on_start = BenchmarkAlreadyRunningError("bench_xyz is already running")
    result = routes.handle_post_run("standard", "quick", "m")
    assert result["success"] is False
    assert "already running" in result["error"]


def test_get_active_returns_the_current_run():
    assert routes.handle_get_active() == {"success": True, "active": {"run_id": "bench_abc123"}}


def test_post_cancel_delegates_to_the_engine(_fake_engine):
    result = routes.handle_post_cancel("bench_abc123")
    assert result == {"success": True, "run_id": "bench_abc123"}
    assert _fake_engine.cancelled == ["bench_abc123"]


def test_get_run_returns_not_found_for_an_unknown_id():
    result = routes.handle_get_run("does-not-exist")
    assert result["success"] is False


def test_get_run_returns_the_run_for_a_known_id():
    result = routes.handle_get_run("bench_abc123")
    assert result == {"success": True, "run": {"run_id": "bench_abc123"}}


def test_get_compare_passes_the_run_id_list_through():
    result = routes.handle_get_compare(["a", "b"])
    assert result["runs"] == [{"run_id": "a"}, {"run_id": "b"}]
