"""TaskDecomposer._classify_task — chantier Laya, 2026-09-27. Same
substring-vs-word bug as AdaptiveRouter._infer_task_type, found
independently: "test" matched inside "latest"/"contest", inflating
TESTING's score for tasks that never mention testing."""
from __future__ import annotations

from backend.mission.planner.planner_models import TaskCategory
from backend.mission.planner.task_decomposer import TaskDecomposer


def _decomposer() -> TaskDecomposer:
    return TaskDecomposer()


def test_latest_does_not_falsely_score_as_testing():
    result = _decomposer()._classify_task("upgrade to the latest version of the dependency")
    assert result != TaskCategory.TESTING


def test_a_real_testing_task_still_classifies_as_testing():
    result = _decomposer()._classify_task("write a test to verify the parser")
    assert result == TaskCategory.TESTING
