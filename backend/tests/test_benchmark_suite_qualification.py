"""Qualification: gate-by-gate verdicts over Model Evidence, never a bare
``candidate.global_pct > incumbent.global_pct`` comparison, and never a
verdict for a pair that wasn't measured on the same battery.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from backend.benchmark_suite.evidence import ModelEvidence, QualificationStatus
from backend.benchmark_suite.qualification import (
    QualificationGates, comparable, compare_candidate, qualify,
)


def _evidence(**overrides) -> ModelEvidence:
    base = dict(
        model="gpt-oss-20b-128k", role="code", run_id="r1",
        benchmark_version="1.1.0", task_set_hash="hash1", timestamp=1.0,
        global_pct=90.6, quality_pct=90.6, reliability_pct=100.0, operational_pct=90.6,
        frontier_sustained=8, frontier_peak=8,
        easy_pct=100.0, medium_pct=100.0, hard_pct=90.0, expert_pct=72.0,
        total_tasks=32, timeouts=0, oom=0, invalid_outputs=0, runtime_failures=0,
        validator_failures=0,
        ttft_s=0.3, duration_s=2.0, prompt_tokens=200, output_tokens=100,
        prompt_tps=300.0, generation_tps=25.0, vram_peak_mb=13500, ram_peak_mb=0,
        gpu_util_pct=88.0, runtime="llamacpp", runtime_config={},
    )
    base.update(overrides)
    return ModelEvidence(**base)


def test_qualify_none_is_not_measured():
    verdict = qualify("model-x", "code", None)

    assert verdict.status == QualificationStatus.NOT_MEASURED
    assert verdict.gates == ()


def test_qualify_reference_run_is_qualified():
    """The Qwen3.8/CODE reference the mission names: Global 90.6,
    Reliability 100, Frontier 8/8, 0 timeout, 0 runtime failure."""
    ev = _evidence()

    verdict = qualify("gpt-oss-20b-128k", "code", ev)

    assert verdict.status == QualificationStatus.QUALIFIED
    assert verdict.reasons == []


def test_low_reliability_disqualifies():
    ev = _evidence(reliability_pct=40.0)

    verdict = qualify("m", "code", ev, QualificationGates(min_reliability_pct=90.0))

    assert verdict.status == QualificationStatus.DISQUALIFIED
    assert any("reliability" in r for r in verdict.reasons)


def test_low_quality_disqualifies():
    ev = _evidence(quality_pct=10.0)

    verdict = qualify("m", "code", ev, QualificationGates(min_quality_pct=50.0))

    assert verdict.status == QualificationStatus.DISQUALIFIED


def test_frontier_gate_is_opt_in_and_can_disqualify():
    ev = _evidence(frontier_sustained=2)

    default_verdict = qualify("m", "code", ev)
    assert default_verdict.status == QualificationStatus.QUALIFIED  # gate unset by default

    gated = qualify("m", "code", ev, QualificationGates(min_sustained_frontier=6))
    assert gated.status == QualificationStatus.DISQUALIFIED


def test_operational_failure_gates():
    ev = _evidence(timeouts=3)

    verdict = qualify("m", "code", ev, QualificationGates(max_timeouts=0))

    assert verdict.status == QualificationStatus.DISQUALIFIED
    assert any("timeouts" in r for r in verdict.reasons)


def test_unmeasured_vram_does_not_fail_the_resource_gate():
    """Absence of a signal is not a negative signal — same reasoning as
    CAUSES_IMPUTABLES_AU_MODELE elsewhere in this project."""
    ev = _evidence(vram_peak_mb=None)

    verdict = qualify("m", "code", ev, QualificationGates(max_vram_mb=8000))

    assert verdict.status == QualificationStatus.QUALIFIED


def test_oversized_measured_vram_fails_the_resource_gate():
    ev = _evidence(vram_peak_mb=20000)

    verdict = qualify("m", "code", ev, QualificationGates(max_vram_mb=8000))

    assert verdict.status == QualificationStatus.DISQUALIFIED


def test_comparable_requires_same_role_version_and_task_set_hash():
    a = _evidence()
    b = replace(a, model="candidate")

    ok, reason = comparable(a, b)
    assert ok
    assert reason is None

    diff_role = replace(b, role="reasoning")
    ok, reason = comparable(a, diff_role)
    assert not ok and "rôles" in reason

    diff_hash = replace(b, task_set_hash="hash2")
    ok, reason = comparable(a, diff_hash)
    assert not ok and "task_set_hash" in reason

    diff_version = replace(b, benchmark_version="1.2.0")
    ok, reason = comparable(a, diff_version)
    assert not ok and "version" in reason


def test_compare_candidate_never_ranks_on_global_pct_alone():
    """A candidate with a higher global_pct but worse reliability must not
    be silently preferred — the whole point of gate-by-gate qualification."""
    incumbent_ev = _evidence(model="incumbent", global_pct=85.0, reliability_pct=100.0,
                             timeouts=0)
    candidate_ev = _evidence(model="candidate", global_pct=92.0, reliability_pct=40.0,
                             timeouts=5)

    result = compare_candidate(
        "candidate", "incumbent", "code", candidate_ev, incumbent_ev,
        QualificationGates(min_reliability_pct=90.0),
    )

    assert result.comparable
    assert result.deltas["global_pct"] == pytest.approx(7.0)
    assert result.candidate.status == QualificationStatus.DISQUALIFIED
    assert result.incumbent.status == QualificationStatus.QUALIFIED
    assert result.recommended == "incumbent"


def test_compare_candidate_no_leaderboard_when_both_qualified():
    incumbent_ev = _evidence(model="incumbent")
    candidate_ev = _evidence(model="candidate", global_pct=95.0)

    result = compare_candidate(
        "candidate", "incumbent", "code", candidate_ev, incumbent_ev, QualificationGates(),
    )

    assert result.candidate.status == QualificationStatus.QUALIFIED
    assert result.incumbent.status == QualificationStatus.QUALIFIED
    assert result.recommended is None  # no automatic tie-break


def test_compare_candidate_not_measured_never_wins():
    incumbent_ev = _evidence(model="incumbent")

    result = compare_candidate(
        "candidate", "incumbent", "code", None, incumbent_ev, QualificationGates(),
    )

    assert result.candidate.status == QualificationStatus.NOT_MEASURED
    assert result.recommended == "incumbent"
    assert not result.comparable
