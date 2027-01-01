"""Runtime Recommender for the Intelligent Mission Planner (HOS-042).

Recommends optimal runtime/model for each task node using
Runtime Intelligence Layer, Discovery Engine, and Orchestrator.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from backend.benchmark_suite.evidence import QualificationStatus
from backend.benchmark_suite.qualification import QualificationVerdict
from backend.mission.planner.planner_models import (
    ComplexityEstimate,
    RuntimeRecommendation,
    TaskBreakdown,
    TaskCategory,
)

#: ``(role_name, model_tag) -> QualificationVerdict`` — see
#: ``RuntimeRecommender.__init__``.
EvidenceLookup = Callable[[str, str], QualificationVerdict]

# Complexity level → roles in config/models.yaml, ordered from primary
# choice to fallback. Role *names* rather than tags: the tags they resolve
# to have already changed once this deployment's lifetime (phi4:14b ->
# phi4-reasoning:14b-q4_K_M, qwen3:8b -> qwen3.5:9b) while the roles stayed
# stable, so resolving through config/models.yaml at call time is what
# keeps this mapping from re-drifting into naming models nobody installed
# — exactly the defect this replaced (see CHANGELOG).
_TIER_ROLES: dict[str, list[str]] = {
    "critical": ["code", "reasoning_escalation", "advanced_analysis"],
    "high": ["orchestrator", "reasoning", "security"],
    "medium": ["standard", "double_check"],
    "low": ["swift", "double_check"],
}


def _build_tier_mapping() -> dict[str, list[tuple[str, str]]]:
    """(role_name, model_tag) pairs, in preference order, per tier — the
    role name is kept alongside the tag it resolved to (rather than
    discarded, as before evidence-awareness existed) because Benchmark
    Suite evidence is keyed by (model, role), not by tag alone."""
    try:
        from backend.core.config import load_models_config

        roles: dict[str, dict[str, Any]] = load_models_config().get("roles") or {}
    except Exception:
        # A missing/unreadable config/models.yaml must not take the whole
        # module down at import time.
        return {}

    mapping: dict[str, list[tuple[str, str]]] = {}
    for level, role_names in _TIER_ROLES.items():
        pairs = [(r, roles[r]["model"]) for r in role_names if r in roles]
        if pairs:
            mapping[level] = pairs
    return mapping


class RuntimeRecommender:
    """Recommends runtime configurations for mission tasks.

    Uses category-based heuristics — can be enhanced with
    real RuntimeIntelligence (HOS-037) and Discovery (HOS-040) integration.
    """

    # Category → benchmark profile mapping
    _CATEGORY_PROFILE: dict[TaskCategory, str] = {
        TaskCategory.ANALYSIS: "reasoning",
        TaskCategory.DESIGN: "reasoning",
        TaskCategory.IMPLEMENTATION: "coding",
        TaskCategory.TESTING: "coding",
        TaskCategory.DOCUMENTATION: "general_chat",
        TaskCategory.DEPLOYMENT: "general_chat",
        TaskCategory.REVIEW: "reasoning",
        TaskCategory.PLANNING: "reasoning",
        TaskCategory.INTEGRATION: "coding",
        TaskCategory.OPTIMIZATION: "coding",
        TaskCategory.SECURITY: "coding",
        TaskCategory.CUSTOM: "general_chat",
    }

    # Complexity → model tier mapping, resolved from config/models.yaml —
    # see _build_tier_mapping. Six of these six tags were never installed
    # in any deployment of this project before this fix (qwen3:30b-coder,
    # phi4:14b, qwen3:14b, gemma3:12b, codellama:13b, llama3.2:3b).
    _TIER_MAPPING: dict[str, list[tuple[str, str]]] = _build_tier_mapping()

    def __init__(self, *, evidence_lookup: Optional[EvidenceLookup] = None) -> None:
        """``evidence_lookup`` (role_name, model_tag) -> QualificationVerdict,
        Phase 4: makes the heuristic tier selection evidence-aware without
        changing what it does when unset (the default, and every existing
        caller/test) — ``None`` reproduces the exact tag chosen before this
        parameter existed.

        Deliberately a soft nudge, not a hard gate: only a **measured,
        negative** verdict (DISQUALIFIED) skips the primary choice in favour
        of the tier's own next alternative. NOT_MEASURED/UNKNOWN never skips
        anything — a fresh deployment with zero Benchmark Suite runs must
        recommend exactly as it always has, not refuse every role for lack
        of evidence nobody was asked to produce yet. Hard qualification
        gates (required, not advisory) belong to AdaptiveRouter, one layer
        up, where a caller can opt in explicitly.
        """
        self._evidence_lookup = evidence_lookup

    def recommend(
        self,
        task: TaskBreakdown,
        estimate: ComplexityEstimate,
    ) -> RuntimeRecommendation:
        """Recommend runtime for a single task.

        Args:
            task: The task breakdown
            estimate: The complexity estimate for this task

        Returns:
            RuntimeRecommendation with preferred runtime and alternatives.
        """
        profile = self._CATEGORY_PROFILE.get(task.category, "general_chat")

        # Select model tier based on complexity
        tier = self._TIER_MAPPING.get(estimate.complexity_level) or self._TIER_MAPPING.get("medium") or []
        pairs = list(tier)
        evidence_note = ""
        if self._evidence_lookup is not None and pairs:
            pairs, evidence_note = self._apply_evidence_gate(pairs)

        tags = [tag for _role, tag in pairs]
        primary = tags[0] if tags else "qwen3.5:9b"
        alternatives = tags[1:] if len(tags) > 1 else []
        fallback = tags[1] if len(tags) > 1 else primary

        # Build reasoning
        reasoning = (
            f"Category '{task.category.value}' maps to profile '{profile}'. "
            f"Complexity level '{estimate.complexity_level}' ({estimate.complexity_score}/10) "
            f"suggests {primary}. Risk: {estimate.risk_level.value}."
        ) + evidence_note

        if estimate.estimated_vram_gb > 8.0:
            reasoning += f" High VRAM estimate ({estimate.estimated_vram_gb}GB) — consider smaller model."
            alternatives.insert(0, "qwen3:4b")

        # Confidence based on how well the recommendation matches
        confidence = estimate.confidence
        if estimate.complexity_level in ("critical", "high"):
            confidence = min(confidence, 0.7)  # higher uncertainty for complex tasks

        return RuntimeRecommendation(
            task_id=task.task_id,
            runtime_id="",
            model_name=primary,
            benchmark_profile=profile,
            priority=estimate.suggested_priority,
            confidence=round(confidence, 2),
            reasoning=reasoning,
            alternatives=[a for a in alternatives if a != primary][:3],
            fallback_runtime=fallback,
        )

    def _apply_evidence_gate(
        self, pairs: list[tuple[str, str]],
    ) -> tuple[list[tuple[str, str]], str]:
        """Reorder ``pairs`` so a DISQUALIFIED primary drops behind any
        candidate that isn't — order otherwise preserved. Never removes a
        candidate outright: a tier that is entirely DISQUALIFIED still
        returns its original primary rather than an empty tier, which
        ``recommend`` would have no honest fallback for."""
        assert self._evidence_lookup is not None
        verdicts: list[tuple[tuple[str, str], QualificationVerdict]] = []
        for role_name, tag in pairs:
            try:
                verdicts.append(((role_name, tag), self._evidence_lookup(role_name, tag)))
            except Exception:
                verdicts.append(((role_name, tag), QualificationVerdict(
                    model=tag, role=role_name, status=QualificationStatus.UNKNOWN)))

        disqualified = [pv for pv in verdicts if pv[1].status == QualificationStatus.DISQUALIFIED]
        if not disqualified or len(disqualified) == len(verdicts):
            return pairs, ""

        ordered = [pv[0] for pv in verdicts if pv[1].status != QualificationStatus.DISQUALIFIED]
        ordered += [pv[0] for pv in verdicts if pv[1].status == QualificationStatus.DISQUALIFIED]
        skipped = ", ".join(f"{tag} ({role})" for role, tag in
                            (pv[0] for pv in disqualified))
        return ordered, f" Benchmark Suite disqualified: {skipped} — reordered behind it."

    def recommend_all(
        self,
        tasks: list[TaskBreakdown],
        estimates: dict[str, ComplexityEstimate],
    ) -> dict[str, RuntimeRecommendation]:
        """Recommend runtimes for all tasks."""
        return {
            t.task_id: self.recommend(t, estimates.get(t.task_id, ComplexityEstimate()))
            for t in tasks
        }
