"""STANDARD battery: structural shape plus self-consistency — for a
representative task per category and difficulty tier, the correct answer
(computed independently by reading the task's own prompt) must score 1.0
against the real validator, proving expected/required/accepted actually
match the prompt it's paired with.
"""
from __future__ import annotations

from backend.benchmark_suite import registry, validators
from backend.benchmark_suite.schema import Role


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.STANDARD)}
    return tasks[task_id]


def _score(task_id: str, output: str) -> float:
    task = _by_id(task_id)
    score, _ = validators.validate(task.validator, output, task.validator_args, {})
    return score


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.STANDARD)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))


def test_s1_qa():
    assert _score("std-s1-t1", "1998") == 1.0


def test_s1_synthesis():
    assert _score("std-s1-t2", "A kite competition takes place on March 14.") == 1.0


def test_s1_reasoning():
    assert _score("std-s1-t3", "yes") == 1.0


def test_s1_calibrated_uncertainty():
    assert _score("std-s1-t4", "cannot be determined") == 1.0


def test_s2_factuality():
    assert _score("std-s2-t2", "42") == 1.0


def test_s3_synthesis_three_sources():
    assert _score("std-s3-t2", "Priya Nandan captains the team, and it was held in Dunmoor.") == 1.0


def test_s3_reasoning_combined_weight():
    assert _score("std-s3-t3", "yes") == 1.0


def test_s5_synthesis_disambiguates_namesake():
    assert _score("std-s5-t1", "Dr. Elena Kowalski led it, reporting a 22% reduction.") == 1.0


def test_s5_synthesis_rejects_the_near_homophone_decoy_name_and_number():
    """Phase 2 addition: Source C's "Elena Kowalsky" / 24% is a deliberate
    near-duplicate of the real Source B "Elena Kowalski" / Source A 22% —
    grabbing the decoy's name+number pair must not satisfy contains_all."""
    assert _score("std-s5-t1", "Dr. Elena Kowalsky led it, reporting a 24% reduction.") == 0.0


def test_s5_reasoning_hazmat_exception_applied_across_three_parcels():
    """Phase 2 revision: now 3 parcels and a second exclusion rule (customs
    hold) from the same Source A memo — Tomassi is still the only one that
    clears every condition."""
    assert _score("std-s5-t2", "Tomassi") == 1.0


def test_s5_reasoning_rejects_the_customs_hold_decoy():
    assert _score("std-s5-t2", "Okafor") == 0.0


def test_s5_factuality_correct_source_over_the_flagged_error():
    """Phase 2 revision: Source A gives 130-50=80; Source B explicitly
    flags a tempting "92" as a data-entry error. The correct answer must
    come from Source A's arithmetic, not Source B's discredited figure."""
    assert _score("std-s5-t3", "80") == 1.0
    assert _score("std-s5-t3", "92") == 0.0


def test_s5_calibrated_uncertainty_two_source_version():
    assert _score("std-s5-t4", "cannot be determined") == 1.0


def test_s6_synthesis_computed_value():
    assert _score("std-s6-t1", "16000") == 1.0


def test_s6_reasoning_expired_flag_qualifies_boone():
    """Phase 2 revision: dates instead of stated relative offsets — Boone
    flagged 2024-11-20 is >12 months before the stated "today"
    (2026-06-15); Soto flagged 2025-09-10 is inside the 12-month window.
    Verified: 2026-06-15 minus 12 months = 2025-06-15; Boone's flag date
    is before that cutoff (outside the window, qualifies), Soto's is after
    it (inside the window, excluded)."""
    assert _score("std-s6-t2", "Boone") == 1.0


def test_s6_factuality_computed_from_before_after_totals():
    """Phase 2 revision: 48-42=6 (was directly stated before); the planned
    2026 total (57) is a decoy that must not be subtracted from instead."""
    assert _score("std-s6-t3", "6") == 1.0
    assert _score("std-s6-t3", "9") == 0.0  # 57-48, the wrong decoy subtraction


def test_s7_qa_long_incident_report():
    assert _score("std-s7-t1", "43") == 1.0


def test_s7_synthesis_long_transcript():
    assert _score("std-s7-t2", "68% supported it, and the final vote was 5 to 2 in favor.") == 1.0


def test_s7_synthesis_rejects_the_shelved_foss_road_survey_percentage():
    """Phase 2 addition: session 199's 71% is a different, shelved, never-
    voted-on garden proposal for a different site — topically close to the
    real Elm Terrace 68%/session 214 answer. contains_all gives partial
    credit per matching required item (its own documented design, see the
    std-s8-t2 partial-credit test below): "5 to 2" still matches, "68%"
    does not, so the wrong percentage costs exactly that one item, not the
    whole answer — never a full 1.0."""
    assert _score("std-s7-t2", "71% supported it, and the final vote was 5 to 2 in favor.") == 0.5


def test_s7_reasoning_mentorship_exception_qualifies_priya():
    assert _score("std-s7-t3", "Priya") == 1.0


def test_s7_calibrated_uncertainty_long_briefing():
    assert _score("std-s7-t4", "not disclosed") == 1.0


def test_s8_reasoning_excludes_disqualified():
    assert _score("std-s8-t1", "Corvid") == 1.0


def test_s8_synthesis_structured_json():
    assert _score(
        "std-s8-t2",
        '{"date": "September 3, 2031", "ambassador": "Yusuf Demir", "city": "Threnmoor"}',
    ) == 1.0


def test_s8_factuality_long_expedition_log():
    assert _score("std-s8-t3", "11") == 1.0


def test_s8_calibrated_uncertainty():
    assert _score("std-s8-t4", "cannot be determined") == 1.0


# ── traps: the tempting wrong answer a model that skims (instead of
# disambiguating) would give must score 0, or the "hard" tier isn't
# actually harder than a plain lookup ──────────────────────────────────

def test_s5_calibrated_uncertainty_rejects_the_wrong_subsidiarys_salary():
    assert _score("std-s5-t4", "$58,000") == 0.0


def test_s8_synthesis_only_partial_credit_for_the_near_duplicate_ambassador_name():
    # json_schema gives partial credit per matching field (its own documented
    # design) — the wrong-ambassador answer must lose exactly that one
    # field's credit (2 of 3 keys still correct), not score as if unaffected.
    assert _score(
        "std-s8-t2",
        '{"date": "September 3, 2031", "ambassador": "Yusuf Demirci", "city": "Threnmoor"}',
    ) == 2 / 3


def test_s8_calibrated_uncertainty_rejects_last_years_percentage():
    assert _score("std-s8-t4", "30%") == 0.0


def test_s6_reasoning_rejects_the_researcher_still_inside_the_flag_window():
    assert _score("std-s6-t2", "Soto") == 0.0
