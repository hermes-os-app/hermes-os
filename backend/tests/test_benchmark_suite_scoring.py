"""score_run: frontier, per-difficulty percentages, quality vs reliability.

Quality and reliability are deliberately two different numbers: a task
that timed out is a reliability problem (the attempt never finished), not
a quality-0 answer — conflating them would make a flaky runtime look like
an incompetent model, the class of false failure CLAUDE.md warns against.
"""
from __future__ import annotations

from backend.benchmark_suite.schema import Role, TaskOutcome, TaskResult, TaskSpec
from backend.benchmark_suite.scoring import score_run


def _task(step: int, task_id: str = "t") -> TaskSpec:
    return TaskSpec(
        id=f"{task_id}-s{step}", role=Role.STANDARD, step=step, title="t",
        category="c", quick=False, validator="exact_match",
    )


def _result(step: int, score: float, outcome: TaskOutcome = TaskOutcome.OK) -> TaskResult:
    return TaskResult(task=_task(step), outcome=outcome, score=score, passed=score >= 0.999)


def test_frontier_is_the_last_step_that_clears_60_percent():
    results = [_result(s, 1.0) for s in range(1, 5)] + [_result(s, 0.0) for s in range(5, 9)]
    summary = score_run("r1", results)
    assert summary.frontier == 4


def test_frontier_is_none_when_no_step_ever_clears():
    results = [_result(s, 0.3) for s in range(1, 9)]
    summary = score_run("r1", results)
    assert summary.frontier is None


def test_frontier_takes_the_last_qualifying_step_even_if_a_lower_one_failed():
    """"Dernière étape avec >= 60%" is read literally: a non-monotonic
    model (fails S5, recovers S6) reports frontier=6, not 4."""
    results = (
        [_result(s, 1.0) for s in (1, 2, 3, 4)]
        + [_result(5, 0.0)]
        + [_result(6, 1.0)]
        + [_result(s, 0.0) for s in (7, 8)]
    )
    summary = score_run("r1", results)
    assert summary.frontier == 6


def test_peak_frontier_matches_the_old_frontier_field_exactly():
    """frontier is kept for back-compat and must always equal peak_frontier
    — old readers of `frontier` see no behaviour change."""
    results = (
        [_result(s, 1.0) for s in (1, 2, 3, 4)]
        + [_result(5, 0.0)] + [_result(6, 1.0)]
        + [_result(s, 0.0) for s in (7, 8)]
    )
    summary = score_run("r1", results)
    assert summary.peak_frontier == summary.frontier == 6


def test_sustained_frontier_stops_at_the_first_gap_unlike_peak_frontier():
    """The same non-monotonic curve as the peak_frontier test above: S5
    dips below threshold, S6 recovers. sustained_frontier must report 4
    (the run held the line through S4, no further) while peak_frontier
    still reports 6 — that gap is the entire reason both fields exist."""
    results = (
        [_result(s, 1.0) for s in (1, 2, 3, 4)]
        + [_result(5, 0.0)] + [_result(6, 1.0)]
        + [_result(s, 0.0) for s in (7, 8)]
    )
    summary = score_run("r1", results)
    assert summary.sustained_frontier == 4
    assert summary.peak_frontier == 6


def test_sustained_frontier_equals_peak_frontier_on_a_monotonic_curve():
    results = [_result(s, 1.0) for s in range(1, 5)] + [_result(s, 0.0) for s in range(5, 9)]
    summary = score_run("r1", results)
    assert summary.sustained_frontier == summary.peak_frontier == 4


def test_sustained_frontier_is_none_when_even_step_1_fails():
    results = [_result(1, 0.0)] + [_result(s, 1.0) for s in range(2, 9)]
    summary = score_run("r1", results)
    assert summary.sustained_frontier is None
    assert summary.peak_frontier == 8


def test_validator_errors_are_not_counted_against_reliability():
    """A validator exception is this codebase's bug, never evidence the
    model or runtime failed — must not lower reliability_pct the way a
    real timeout/OOM/runtime_error does."""
    results = [
        _result(1, 1.0, TaskOutcome.OK),
        _result(2, 0.0, TaskOutcome.VALIDATOR_ERROR),
    ]
    summary = score_run("r1", results)
    assert summary.validator_errors == 1
    assert summary.reliability_pct == 100.0


def test_operational_pct_blends_quality_and_reliability():
    results = [
        _result(1, 1.0, TaskOutcome.OK), _result(2, 1.0, TaskOutcome.OK),
        _result(3, 0.0, TaskOutcome.TIMEOUT), _result(4, 0.0, TaskOutcome.TIMEOUT),
    ]
    summary = score_run("r1", results)
    assert summary.quality_pct == 100.0
    assert summary.reliability_pct == 50.0
    assert summary.operational_pct == 50.0  # 100% quality x 50% reliability


def test_run_always_scores_all_eight_steps_when_present():
    results = [_result(s, 0.5) for s in range(1, 9)]
    summary = score_run("r1", results)
    assert [s.step for s in summary.steps] == list(range(1, 9))


def test_difficulty_percentages_average_the_right_steps():
    results = (
        [_result(1, 1.0), _result(2, 1.0)]       # easy: 100%
        + [_result(3, 0.5), _result(4, 0.5)]      # medium: 50%
        + [_result(5, 0.0), _result(6, 0.0)]      # hard: 0%
        + [_result(7, 0.25), _result(8, 0.25)]    # expert: 25%
    )
    summary = score_run("r1", results)
    assert summary.easy_pct == 100.0
    assert summary.medium_pct == 50.0
    assert summary.hard_pct == 0.0
    assert summary.expert_pct == 25.0


def test_quality_excludes_runtime_failures_but_reliability_counts_them():
    results = [
        _result(1, 1.0, TaskOutcome.OK),
        _result(2, 1.0, TaskOutcome.OK),
        _result(3, 0.0, TaskOutcome.TIMEOUT),
        _result(4, 0.0, TaskOutcome.OOM),
    ]
    summary = score_run("r1", results)
    assert summary.quality_pct == 100.0  # only the two OK tasks count
    assert summary.reliability_pct == 50.0  # 2 of 4 tasks failed to run
    assert summary.timeouts == 1
    assert summary.oom == 1


def test_global_pct_weighs_every_task_equally():
    results = [_result(1, 1.0), _result(2, 0.0), _result(3, 0.0), _result(4, 0.0)]
    summary = score_run("r1", results)
    assert summary.global_pct == 25.0


def test_empty_run_does_not_crash():
    summary = score_run("empty", [])
    assert summary.global_pct == 0.0
    assert summary.frontier is None
    assert summary.reliability_pct == 100.0
