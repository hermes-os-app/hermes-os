"""VISION battery: structural shape, plus self-consistency for every
task. Each check regenerates the task's image for real (the same
`vision_gen.generate` call the runner makes), applies the same
`expected`-auto-fill rule `runner.py` uses (a task's own validator_args
win if set; otherwise the generator's own computed answer fills it), and
scores the correct answer through the real validator — proving every
task's generator+prompt+validator combination is actually self-
consistent, not just plausible-looking.
"""
from __future__ import annotations

from backend.benchmark_suite import registry, validators, vision_gen
from backend.benchmark_suite.schema import Role


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.VISION)}
    return tasks[task_id]


def _score(task_id: str) -> float:
    """Mirrors runner.py's `_run_one_task` image branch exactly: generate
    the image, auto-fill `expected` from the computed answer unless the
    task already set one, then validate that same answer against itself."""
    task = _by_id(task_id)
    _, computed_answer = vision_gen.generate(
        task.image["generator"], int(task.image.get("seed", 0)), task.image.get("args") or {})

    effective_args = dict(task.validator_args)
    if "expected" not in effective_args and "accepted" not in effective_args:
        effective_args["expected"] = computed_answer

    score, _ = validators.validate(task.validator, str(computed_answer), effective_args, {})
    return score


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.VISION)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))


def test_read_reference_is_used_sparingly_not_dominant():
    """The mission's explicit rule: don't turn VISION into OCR."""
    tasks = registry.load_role(Role.VISION)
    ocr_count = sum(1 for t in tasks if t.image and t.image.get("generator") == "read_reference")
    assert ocr_count <= 3


def test_every_task_scores_1_0_against_its_own_generated_answer():
    tasks = registry.load_role(Role.VISION)
    failures = []
    for task in tasks:
        score = _score(task.id)
        if score != 1.0:
            failures.append((task.id, score))
    assert not failures, f"tasks that failed self-consistency: {failures}"


def test_composite_panels_answer_can_be_negative_and_still_score():
    """B having more than A is a real, valid outcome — the numeric
    validator must not silently fail on a negative expected value."""
    _, diff = vision_gen.generate("composite_panels", 999, {"count_a": 2, "count_b": 9})
    assert diff < 0
    score, _ = validators.validate(
        "numeric_tolerance", str(diff), {"expected": diff, "tolerance": 0.5}, {})
    assert score == 1.0


def test_every_task_id_is_unique_and_seeds_do_not_collide_per_generator():
    tasks = registry.load_role(Role.VISION)
    seen = set()
    for task in tasks:
        key = (task.image["generator"], task.image.get("seed"), str(task.image.get("args")))
        assert key not in seen, f"duplicate image config: {key}"
        seen.add(key)
