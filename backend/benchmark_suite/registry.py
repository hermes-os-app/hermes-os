"""Loads task batteries from YAML — the "data/config driven" contract:
adding a task or a role never touches engine code, only `tasks/<role>.yaml`.

Each file is validated at load time (never at run time, so a broken
battery fails loudly before a model ever gets paged in): exactly 8 steps,
exactly 4 tasks per step, unique ids, every ``validator`` a name
``validators.VALIDATORS`` actually has, and exactly one ``quick: true``
task per step (Quick must stay a deterministic, difficulty-spanning
subset — 8 tasks, one per step — not an arbitrary handful).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from backend.benchmark_suite.schema import (
    STEPS_PER_BATTERY, TASKS_PER_STEP, Role, TaskSpec, canonical_hash,
)
from backend.benchmark_suite.validators import VALIDATORS

_TASKS_DIR = Path(__file__).resolve().parent / "tasks"


class TaskRegistryError(ValueError):
    """A battery file's structure is broken — refused, not patched around."""


def _task_file(role: Role) -> Path:
    return _TASKS_DIR / f"{role.value}.yaml"


def _parse_task(role: Role, step: int, raw: dict[str, Any]) -> TaskSpec:
    validator = str(raw.get("validator") or "")
    if validator not in VALIDATORS:
        raise TaskRegistryError(
            f"{role.value} step {step}: unknown validator {validator!r} — "
            f"known: {sorted(VALIDATORS)}"
        )
    task_id = str(raw.get("id") or "")
    if not task_id:
        raise TaskRegistryError(f"{role.value} step {step}: task has no id")
    return TaskSpec(
        id=task_id, role=role, step=step,
        title=str(raw.get("title") or task_id),
        category=str(raw.get("category") or ""),
        quick=bool(raw.get("quick", False)),
        validator=validator,
        validator_args=dict(raw.get("validator_args") or {}),
        prompt=raw.get("prompt"),
        messages=raw.get("messages"),
        tools=raw.get("tools"),
        world=raw.get("world"),
        image=raw.get("image"),
        expected=raw.get("expected"),
        timeout_s=float(raw.get("timeout_s", 120.0)),
        max_tokens=int(raw["max_tokens"]) if "max_tokens" in raw else None,
        think=raw.get("think"),
    )


def _validate_battery(role: Role, steps: dict[int, list[TaskSpec]]) -> None:
    missing_steps = set(range(1, STEPS_PER_BATTERY + 1)) - set(steps)
    if missing_steps:
        raise TaskRegistryError(f"{role.value}: missing step(s) {sorted(missing_steps)}")
    seen_ids: set[str] = set()
    for step, tasks in steps.items():
        if len(tasks) != TASKS_PER_STEP:
            raise TaskRegistryError(
                f"{role.value} step {step}: expected {TASKS_PER_STEP} tasks, got {len(tasks)}"
            )
        quick_count = sum(1 for t in tasks if t.quick)
        if quick_count != 1:
            raise TaskRegistryError(
                f"{role.value} step {step}: expected exactly 1 quick task, got {quick_count}"
            )
        for task in tasks:
            if task.id in seen_ids:
                raise TaskRegistryError(f"{role.value}: duplicate task id {task.id!r}")
            seen_ids.add(task.id)


@lru_cache(maxsize=None)
def load_role(role: Role) -> tuple[TaskSpec, ...]:
    """The full, validated 32-task battery for one role, in step order.

    Cached: the YAML is only ever read once per process, same reasoning
    as PREDEFINED_MODELS — a battery is fixed content, not state that
    changes at runtime. Tests that need a fresh read clear the cache
    explicitly (``load_role.cache_clear()``).
    """
    path = _task_file(role)
    if not path.exists():
        raise TaskRegistryError(f"no battery file for role {role.value}: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    steps_raw = raw.get("steps") or {}

    steps: dict[int, list[TaskSpec]] = {}
    for step_key, step_tasks in steps_raw.items():
        step = int(step_key)
        steps[step] = [_parse_task(role, step, t) for t in (step_tasks or [])]

    _validate_battery(role, steps)

    ordered: list[TaskSpec] = []
    for step in range(1, STEPS_PER_BATTERY + 1):
        ordered.extend(steps[step])
    return tuple(ordered)


def task_set_hash(role: Role) -> str:
    """Reproducibility's own fingerprint: two runs with the same hash used
    literally the same task content, not just the same role name — a
    battery file edited between runs must not silently claim to be the
    same experiment."""
    path = _task_file(role)
    contenu = path.read_text(encoding="utf-8")
    if role is Role.VISION:
        # 2026-09-27 : les images de VISION sont dessinées par
        # vision_gen.py — elles *sont* le contenu des tâches. Le hachage
        # ne couvrait que le YAML : corriger un générateur (une boîte
        # dessinée hors du cadre) aurait laissé les runs faits sur les
        # images fausses se dire la même expérience que les suivants.
        contenu += (Path(__file__).with_name("vision_gen.py")).read_text(encoding="utf-8")
    return canonical_hash(role.value, contenu)


def select_tasks(role: Role, *, quick: bool) -> list[TaskSpec]:
    """Full (32) or Quick (8, one per step, difficulty-spanning)."""
    tasks = load_role(role)
    return [t for t in tasks if t.quick] if quick else list(tasks)


def all_roles() -> list[Role]:
    return list(Role)
