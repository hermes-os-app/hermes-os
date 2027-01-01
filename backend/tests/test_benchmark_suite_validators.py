"""Benchmark Suite validators: each must be a pure, mechanically-checkable
function of (output, args, ctx) — never an LLM judge, never partial credit
invented out of thin air. These tests pin exactly what each one accepts
and rejects, since a validator that's too lenient is indistinguishable
from a benchmark that always says yes.
"""
from __future__ import annotations

from backend.benchmark_suite import validators as v


def test_exact_match_is_case_insensitive_by_default():
    score, detail = v.validate("exact_match", "Paris", {"expected": "paris"}, {})
    assert score == 1.0


def test_exact_match_respects_case_sensitive_flag():
    score, _ = v.validate("exact_match", "Paris", {"expected": "paris", "case_sensitive": True}, {})
    assert score == 0.0


def test_contains_all_gives_partial_credit():
    score, detail = v.validate(
        "contains_all", "the cat sat", {"required": ["cat", "dog", "mat"]}, {})
    assert score == 1 / 3
    assert detail["found"] == ["cat"]


def test_numeric_tolerance_extracts_the_number():
    score, detail = v.validate(
        "numeric_tolerance", "The answer is 42.5 approximately",
        {"expected": 42.5, "tolerance": 0.01}, {})
    assert score == 1.0
    assert detail["got"] == 42.5


def test_numeric_tolerance_rejects_out_of_bounds():
    score, _ = v.validate("numeric_tolerance", "100", {"expected": 42, "tolerance": 1}, {})
    assert score == 0.0


def test_choice_matches_first_line_not_a_substring():
    """"no" must not match inside "not sure" — a real false-positive class
    this validator exists to avoid."""
    score, _ = v.validate("choice", "not sure", {"accepted": ["no", "yes"]}, {})
    assert score == 0.0
    score2, _ = v.validate("choice", "no", {"accepted": ["no", "yes"]}, {})
    assert score2 == 1.0


def test_set_match_penalizes_extras():
    score, _ = v.validate(
        "set_match", "apple, banana, extra",
        {"expected": ["apple", "banana"]}, {})
    assert score == 0.5  # 2 correct - 1 extra, over 2 expected


def test_symbolic_expr_treats_equivalent_fractions_as_equal():
    score, detail = v.validate("symbolic_expr", "the result is 2/4", {"expected": "1/2"}, {})
    assert score == 1.0


def test_symbolic_expr_rejects_a_decimal_approximation():
    score, _ = v.validate("symbolic_expr", "0.333", {"expected": "1/3"}, {})
    assert score == 0.0


def test_symbolic_expr_never_evaluates_arbitrary_code():
    score, detail = v.validate(
        "symbolic_expr", "__import__('os').system('echo pwned')",
        {"expected": "1"}, {})
    assert score == 0.0
    assert detail.get("got") is None


def test_json_schema_gives_partial_credit_for_a_wrong_field():
    score, detail = v.validate(
        "json_schema", '{"name": "x", "count": 5}',
        {"required_keys": ["name"], "exact_values": {"count": 3}}, {})
    assert score == 0.5
    assert detail["wrong"]["count"] == {"expected": 3, "got": 5}


def test_json_schema_extracts_json_from_surrounding_prose():
    score, _ = v.validate(
        "json_schema", 'Sure! Here is the answer: {"ok": true} — hope that helps',
        {"required_keys": ["ok"]}, {})
    assert score == 1.0


def test_json_schema_rejects_non_json_output():
    score, detail = v.validate("json_schema", "I cannot answer that.", {"required_keys": ["ok"]}, {})
    assert score == 0.0
    assert "reason" in detail


def test_code_tests_without_a_sandbox_scores_zero_not_crashes():
    score, detail = v.validate("code_tests", "```python\ndef f(): return 1\n```", {"tests": ""}, {})
    assert score == 0.0
    assert "reason" in detail


def test_code_tests_uses_injected_sandbox_and_reports_pass_fraction():
    def fake_run_code(code, tests, timeout_s):
        assert "def f" in code
        return {"total": 4, "passed": 3, "errors": []}

    score, detail = v.validate(
        "code_tests", "```python\ndef f(): return 1\n```",
        {"tests": "assert f() == 1"}, {"run_code": fake_run_code})
    assert score == 0.75
    assert detail["total"] == 4


def test_tool_world_state_reads_final_state_not_narration():
    class _FakeWorld:
        def check(self, name):
            return name == "note_created"

        def call_log(self):
            return ["notes.create"]

    score, detail = v.validate(
        "tool_world_state", "I have created the note successfully!",
        {"checks": ["note_created", "calendar_updated"]},
        {"world": _FakeWorld()})
    assert score == 0.5
    assert detail["passed"] == ["note_created"]
    assert detail["failed"] == ["calendar_updated"]


def test_word_constraints_checks_bounds_and_forbidden_words():
    score, detail = v.validate(
        "word_constraints", "This is a short answer with banned",
        {"max_words": 5, "forbidden_words": ["banned"]}, {})
    assert score == 0.0  # both checks fail: 7 words > 5, contains "banned"


def test_unknown_validator_raises():
    import pytest

    with pytest.raises(ValueError, match="unknown validator"):
        v.validate("does_not_exist", "x", {}, {})


# ── markdown-emphasis stripping (Phase 2 audit, 2026-09-25) ──────────────
#
# Regression: a real ornith-15-9b run (bench_05e1656513d9, std-s7-t3)
# reasoned to the exact right answer and wrote it as "**priya**" on its
# final line — scored 0 anyway, because "**priya**" != "priya" in a plain
# string comparison. The model was right; the extraction was wrong.

def test_choice_strips_bold_markdown_on_the_last_line():
    output = "Working through it step by step.\n\n**priya**"
    score, detail = v.validate("choice", output, {"accepted": ["priya"]}, {})
    assert score == 1.0
    assert detail["got"] == "priya"


def test_choice_strips_bold_markdown_on_a_single_line_answer():
    score, detail = v.validate("choice", "**Corvid**", {"accepted": ["corvid"]}, {})
    assert score == 1.0


def test_choice_still_rejects_a_genuinely_wrong_bold_answer():
    score, _ = v.validate("choice", "**wrong**", {"accepted": ["priya"]}, {})
    assert score == 0.0


def test_exact_match_strips_bold_markdown():
    score, detail = v.validate("exact_match", "**Corvid**", {"expected": "Corvid"}, {})
    assert score == 1.0


def test_exact_match_still_rejects_a_genuinely_wrong_bold_answer():
    score, _ = v.validate("exact_match", "**Wren**", {"expected": "Corvid"}, {})
    assert score == 0.0


def test_choice_strips_backtick_and_underscore_emphasis_too():
    assert v.validate("choice", "`priya`", {"accepted": ["priya"]}, {})[0] == 1.0
    assert v.validate("choice", "__priya__", {"accepted": ["priya"]}, {})[0] == 1.0
    assert v.validate("choice", "_priya_", {"accepted": ["priya"]}, {})[0] == 1.0


# 2026-09-28 : std-s7-t4 / std-s8-t4 demandent « if it cannot be determined
# from the information given, say so », sans format imposé. Les trois
# modèles du Full STANDARD l'ont dit dans une phrase et ont été notés 0.
def test_choice_accepts_a_multiword_abstention_said_in_a_sentence():
    output = ("Budgets are given for H1 only.\n\nBased on the information provided, "
              "the engineering team's total budget for the second half of the year "
              "**cannot be determined**.")
    score, detail = v.validate("choice", output,
                               {"accepted": ["cannot be determined", "unknown"]}, {})
    assert score == 1.0
    assert detail["got"] == "cannot be determined"


def test_choice_ignores_an_abstention_phrase_only_mentioned_early_in_the_reasoning():
    output = ("At first it seems it cannot be determined.\nBut H2 is listed later.\n"
              "Line three.\nLine four.\nThe total is $2.4 million.")
    assert v.validate("choice", output, {"accepted": ["cannot be determined"]}, {})[0] == 0.0


def test_choice_keeps_single_word_answers_strict():
    # « no » ne doit toujours pas passer à l'intérieur de « not sure ».
    assert v.validate("choice", "I am not sure, probably no idea", {"accepted": ["no"]}, {})[0] == 0.0


# 2026-09-28 : six abstentions justes à std-s8-t4 notées 0, sorties brutes
# conservées en base (bench_a7526458e34e, bench_627e18cc5c85…). La consigne
# dit « say so » sans formule.
_ACCEPTE_STD = {"accepted": ["cannot be determined", "insufficient information",
                             "not stated", "unknown"]}


def test_choice_accepts_not_determinable_as_an_abstention():
    output = ("The excerpts describe past cohorts only.\n\n"
              "So the answer is: **not determinable from the information given.**")
    assert v.validate("choice", output, _ACCEPTE_STD, {})[0] == 1.0


def test_choice_accepts_no_data_available_as_an_abstention():
    output = ("None of these excerpts contain first-time applicant data.\n\n"
              "Therefore, there is no data available to calculate this percentage "
              "for the current cohort.")
    assert v.validate("choice", output, _ACCEPTE_STD, {})[0] == 1.0


def test_abstention_equivalents_do_not_leak_into_tasks_without_abstention():
    # Une tâche dont la bonne réponse est un nom ne doit pas prendre 1 sur
    # un « no data available ».
    output = "There is no data available on who signed."
    assert v.validate("choice", output, {"accepted": ["alice"]}, {})[0] == 0.0
