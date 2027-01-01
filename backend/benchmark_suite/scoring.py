"""Turning a list of TaskResult into a RunSummary.

One rule this module exists to enforce: the run always evaluates every
task S1..S8 (the runner keeps going even after a model collapses early —
see runner.py), so a step's numbers are never missing, only low.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from backend.benchmark_suite.schema import (
    STEP_DIFFICULTY, PASS_SCORE, FRONTIER_THRESHOLD,
    Difficulty, RunSummary, StepScore, TaskOutcome, TaskResult,
)

_DIFFICULTY_STEPS: dict[Difficulty, tuple[int, ...]] = {
    Difficulty.EASY: (1, 2), Difficulty.MEDIUM: (3, 4),
    Difficulty.HARD: (5, 6), Difficulty.EXPERT: (7, 8),
}


def _pct(values: list[float]) -> float:
    return round(100.0 * sum(values) / len(values), 1) if values else 0.0


def score_run(run_id: str, results: list[TaskResult]) -> RunSummary:
    by_step: dict[int, list[TaskResult]] = defaultdict(list)
    for result in results:
        by_step[result.task.step].append(result)

    steps: list[StepScore] = []
    for step in sorted(by_step):
        step_results = by_step[step]
        scores = [r.score for r in step_results]
        passes = [1.0 if r.score >= PASS_SCORE else 0.0 for r in step_results]
        steps.append(StepScore(
            step=step, difficulty=STEP_DIFFICULTY[step],
            pass_rate=_pct(passes) / 100.0,
            mean_score=sum(scores) / len(scores) if scores else 0.0,
            task_count=len(step_results),
        ))

    def _difficulty_pct(diff: Difficulty) -> float:
        wanted = _DIFFICULTY_STEPS[diff]
        scores = [r.score for r in results if r.task.step in wanted]
        return _pct(scores)

    total = len(results)
    global_pct = _pct([r.score for r in results])

    # Quality: mean score over tasks that actually ran to completion —
    # a runtime failure (timeout/OOM/error) isn't the model failing the
    # task's substance, it's the attempt never happening. Reliability
    # (below) is where that gets counted.
    completed = [r for r in results if r.outcome == TaskOutcome.OK]
    quality_pct = _pct([r.score for r in completed])

    timeouts = sum(1 for r in results if r.outcome == TaskOutcome.TIMEOUT)
    oom = sum(1 for r in results if r.outcome == TaskOutcome.OOM)
    invalid = sum(1 for r in results if r.outcome == TaskOutcome.INVALID_OUTPUT)
    runtime_failures = sum(1 for r in results if r.outcome == TaskOutcome.RUNTIME_ERROR)
    # A validator crash is never a model/runtime failure (see runner.py) —
    # excluded from the failure count reliability_pct measures, exactly as
    # CANCELLED already is: neither is evidence about the model.
    validator_errors = sum(1 for r in results if r.outcome == TaskOutcome.VALIDATOR_ERROR)
    failures = timeouts + oom + invalid + runtime_failures
    reliability_pct = round(100.0 * (1.0 - (failures / total if total else 0.0)), 1)
    operational_pct = round(quality_pct * reliability_pct / 100.0, 1)

    # peak_frontier: the old `frontier` behaviour exactly — last step
    # anywhere in S1..S8 that ever cleared the threshold, non-monotonic
    # curves included.
    peak_frontier: Optional[int] = None
    for step_score in sorted(steps, key=lambda s: s.step):
        if step_score.pass_rate >= FRONTIER_THRESHOLD:
            peak_frontier = step_score.step

    # sustained_frontier: the last step N such that every step 1..N is
    # also >=60% — stops at the first gap, so a model that clears S1-S4,
    # dips at S5, then recovers at S6-S8 reports sustained_frontier=4, not
    # 8 (peak_frontier would still say 8 — that's the point of keeping both).
    sustained_frontier: Optional[int] = None
    for step_score in sorted(steps, key=lambda s: s.step):
        if step_score.pass_rate >= FRONTIER_THRESHOLD:
            sustained_frontier = step_score.step
        else:
            break

    return RunSummary(
        run_id=run_id,
        easy_pct=_difficulty_pct(Difficulty.EASY),
        medium_pct=_difficulty_pct(Difficulty.MEDIUM),
        hard_pct=_difficulty_pct(Difficulty.HARD),
        expert_pct=_difficulty_pct(Difficulty.EXPERT),
        global_pct=global_pct,
        quality_pct=quality_pct,
        reliability_pct=reliability_pct,
        frontier=peak_frontier,
        steps=steps,
        timeouts=timeouts, oom=oom, invalid_outputs=invalid,
        runtime_failures=runtime_failures, validator_errors=validator_errors,
        total_tasks=total,
        sustained_frontier=sustained_frontier, peak_frontier=peak_frontier,
        operational_pct=operational_pct,
    )
