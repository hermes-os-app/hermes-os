"""_record_feedback (backend/core/bootstrap/service_registry.py) — chantier
Laya, 2026-09-27. It always re-inferred `task_type` from the task's raw
title by keyword matching, even when a real, more precise signal
(`task.task_type`, threaded from HOS-070) was available and already used
by `_route_decision_for`/`_local_fallback_for` for the model decision
itself — the same `_task_type_hint()`. `ModelPerformanceRecord.task_type`
(G-13's per-model-per-task history) was therefore indexed inconsistently
with the type actually served, a measurement defect invisible in any
single run's report."""
from __future__ import annotations

from backend.core.bootstrap import service_registry
from backend.model_intelligence import routes as mi_routes
from backend.model_intelligence.model_intelligence_models import TaskType


class _Tache:
    """A plain object, not `SimpleNamespace`: the weakref cache elsewhere
    on this path needs a weakly-referenceable object (see
    test_routage_des_capacites.py's identical note)."""

    def __init__(self, task_id: str, title: str, task_type: str) -> None:
        self.task_id = task_id
        self.title = title
        self.task_type = task_type


class _FakeScopedDispatcher:
    def scoped(self, _source):
        return self


class _FakeContainer:
    def get(self, key):
        if key == "event_dispatcher":
            return _FakeScopedDispatcher()
        return None


class _CapturingProfiler:
    def __init__(self) -> None:
        self.records: list = []

    def update_performance(self, record) -> None:
        self.records.append(record)

    def get_records_for_task(self, task_type):
        return []


def test_a_misleading_title_does_not_override_a_real_task_type_hint(monkeypatch):
    profileur = _CapturingProfiler()
    monkeypatch.setattr(mi_routes, "_get_profiler", lambda: profileur)
    executeur = service_registry._make_task_executor(_FakeContainer())

    # The title is full of "chat"-shaped words — keyword inference on it
    # alone would land on TaskType.CHAT — but task_type names real code work.
    tache = _Tache(task_id="t1", title="chat about the discussion", task_type="code_generation")

    executeur._report_execution(tache, "m-test", 10.0, 5, True)

    assert len(profileur.records) == 1
    assert profileur.records[0].task_type == TaskType.CODE_GENERATION


def test_an_unmapped_task_type_falls_back_to_keyword_inference(monkeypatch):
    """No real signal (task_type absent or untranslatable): unchanged
    prior behaviour, never a crash and never a made-up type."""
    profileur = _CapturingProfiler()
    monkeypatch.setattr(mi_routes, "_get_profiler", lambda: profileur)
    executeur = service_registry._make_task_executor(_FakeContainer())

    tache = _Tache(task_id="t1", title="please debug this crash", task_type="")

    executeur._report_execution(tache, "m-test", 10.0, 5, True)

    assert profileur.records[0].task_type == TaskType.DEBUG
