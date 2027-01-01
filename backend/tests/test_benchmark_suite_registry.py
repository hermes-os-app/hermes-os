"""registry.py: a battery file is refused loudly at load time, never at
run time — a model should never get paged into VRAM only to fail on a
malformed task three tasks in. Each test here pins one specific way a
battery file can be broken.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from backend.benchmark_suite import registry
from backend.benchmark_suite.schema import Role

pytestmark = pytest.mark.usefixtures("_isolated_tasks_dir")


@pytest.fixture
def _isolated_tasks_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_TASKS_DIR", tmp_path)
    registry.load_role.cache_clear()
    yield tmp_path
    registry.load_role.cache_clear()


def _task(task_id: str, *, quick: bool = False, validator: str = "exact_match",
         validator_args: dict | None = None) -> dict:
    return {
        "id": task_id, "title": task_id, "category": "c", "quick": quick,
        "validator": validator, "validator_args": validator_args or {"expected": "x"},
        "prompt": "say x",
    }


def _write_valid_battery(tmp_path: Path, role: Role = Role.STANDARD) -> None:
    steps = {}
    for step in range(1, 9):
        tasks = [_task(f"s{step}-t{i}", quick=(i == 0)) for i in range(4)]
        steps[step] = tasks
    (tmp_path / f"{role.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))


def test_a_valid_battery_loads_32_tasks_in_step_order():
    tmp_path = registry._TASKS_DIR
    _write_valid_battery(tmp_path)

    tasks = registry.load_role(Role.STANDARD)

    assert len(tasks) == 32
    assert [t.step for t in tasks] == sorted(t.step for t in tasks)
    assert sum(1 for t in tasks if t.quick) == 8


def test_missing_step_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=(i == 0)) for i in range(4)] for s in range(1, 8)}
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="missing step"):
        registry.load_role(Role.STANDARD)


def test_wrong_task_count_in_a_step_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=(i == 0)) for i in range(4)] for s in range(1, 9)}
    steps[3] = steps[3][:3]  # only 3 tasks in step 3
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="expected 4 tasks"):
        registry.load_role(Role.STANDARD)


def test_duplicate_task_id_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=(i == 0)) for i in range(4)] for s in range(1, 9)}
    steps[2][0]["id"] = steps[1][0]["id"]  # collide with step 1's id
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="duplicate task id"):
        registry.load_role(Role.STANDARD)


def test_unknown_validator_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=(i == 0)) for i in range(4)] for s in range(1, 9)}
    steps[1][0]["validator"] = "made_up_validator"
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="unknown validator"):
        registry.load_role(Role.STANDARD)


def test_a_step_with_no_quick_task_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=False) for i in range(4)] for s in range(1, 9)}
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="exactly 1 quick task"):
        registry.load_role(Role.STANDARD)


def test_a_step_with_two_quick_tasks_is_refused():
    tmp_path = registry._TASKS_DIR
    steps = {s: [_task(f"s{s}-t{i}", quick=(i < 2)) for i in range(4)] for s in range(1, 9)}
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump({"steps": steps}))

    with pytest.raises(registry.TaskRegistryError, match="exactly 1 quick task"):
        registry.load_role(Role.STANDARD)


def test_select_quick_returns_eight_tasks_one_per_step():
    tmp_path = registry._TASKS_DIR
    _write_valid_battery(tmp_path)

    quick = registry.select_tasks(Role.STANDARD, quick=True)

    assert len(quick) == 8
    assert sorted(t.step for t in quick) == list(range(1, 9))


def test_select_full_returns_all_32():
    tmp_path = registry._TASKS_DIR
    _write_valid_battery(tmp_path)

    full = registry.select_tasks(Role.STANDARD, quick=False)

    assert len(full) == 32


def test_task_set_hash_changes_when_content_changes():
    tmp_path = registry._TASKS_DIR
    _write_valid_battery(tmp_path)
    before = registry.task_set_hash(Role.STANDARD)

    steps = yaml.safe_load((tmp_path / f"{Role.STANDARD.value}.yaml").read_text())
    steps["steps"][1][0]["prompt"] = "a different prompt"
    (tmp_path / f"{Role.STANDARD.value}.yaml").write_text(yaml.safe_dump(steps))
    after = registry.task_set_hash(Role.STANDARD)

    assert before != after


def test_task_set_hash_is_stable_for_unchanged_content():
    tmp_path = registry._TASKS_DIR
    _write_valid_battery(tmp_path)

    assert registry.task_set_hash(Role.STANDARD) == registry.task_set_hash(Role.STANDARD)


def test_missing_battery_file_raises_a_clear_error():
    with pytest.raises(registry.TaskRegistryError, match="no battery file"):
        registry.load_role(Role.VISION)
