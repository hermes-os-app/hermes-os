"""AdaptiveRouter._infer_task_type — chantier Laya, 2026-09-27. Keyword
substrings matched fragments of unrelated words: "fix" inside "prefix",
"doc" inside "document", "check" inside almost anything. Fixed via
backend/core/keyword_matching.any_whole_word."""
from __future__ import annotations

from backend.model_intelligence.adaptive_router import AdaptiveRouter
from backend.model_intelligence.model_intelligence_models import TaskType


def _router() -> AdaptiveRouter:
    return AdaptiveRouter()


def test_prefix_does_not_falsely_trigger_debug():
    """"fix" used to match inside "prefix" — a config task about a route
    prefix has nothing to do with debugging."""
    result = _router()._infer_task_type("update the API route prefix")
    assert result != TaskType.DEBUG


def test_a_real_bug_report_still_triggers_debug():
    result = _router()._infer_task_type("please fix this bug in the parser")
    assert result == TaskType.DEBUG


def test_checksum_does_not_falsely_trigger_code_review():
    """"check" used to match inside "checksum" — validating a checksum
    is not a code review."""
    result = _router()._infer_task_type("run the checksum validation on the build artifact")
    assert result != TaskType.CODE_REVIEW


def test_the_shared_resolver_rules_come_first():
    """Repli Mission (chantier Laya) : une tâche sans type structuré est
    jugée par les mêmes règles que Chat et Voice avant les mots-clés du
    routeur — "résume" n'était reconnu par aucun de ces mots-clés."""
    result = _router()._infer_task_type("résume le rapport de la réunion")
    assert result == TaskType.ANALYSIS
