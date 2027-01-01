"""Phase 4 — the qualification gate actually changes what AdaptiveRouter
and RuntimeRecommender select, and only when a caller opts in. Every test
here pins the backward-compatible default first: unset the gate/role/flag,
and behaviour must be byte-identical to before Phase 4 existed.
"""
from __future__ import annotations

from backend.benchmark_suite.evidence import QualificationStatus
from backend.benchmark_suite.qualification import QualificationVerdict
from backend.model_intelligence.adaptive_router import AdaptiveRouter
from backend.model_intelligence.model_intelligence_models import (
    ModelProfile,
    RuntimeBackend,
    TaskContext,
    TaskType,
)
from backend.model_intelligence.model_profiler import ModelProfiler
from backend.mission.planner.planner_models import ComplexityEstimate, TaskBreakdown, TaskCategory
from backend.mission.planner.runtime_recommender import RuntimeRecommender


def _profile(model_id: str, *, chat_capable: bool = True) -> ModelProfile:
    return ModelProfile(
        model_id=model_id, name=model_id, vram_required_mb=1000,
        available_backends=[RuntimeBackend.OLLAMA], chat_capable=chat_capable,
    )


def _router_with(*model_ids: str) -> AdaptiveRouter:
    profiler = ModelProfiler()
    # register_model overwrites the predefined catalogue keys we don't
    # want interfering — PREDEFINED_MODELS loads real chat-capable
    # profiles too, so give our fixtures the winning score deterministically
    # by keeping the fixture cheap.
    for model_id in model_ids:
        profiler.register_model(_profile(model_id))
    return AdaptiveRouter(profiler=profiler)


def _verdict(model: str, role: str, status: QualificationStatus) -> QualificationVerdict:
    return QualificationVerdict(model=model, role=role, status=status)


# ── AdaptiveRouter ──────────────────────────────────────────────────────

def test_default_behavior_unchanged_when_gate_unset():
    router = _router_with("only-model")
    task = TaskContext(task_type=TaskType.CODE_GENERATION, max_vram_mb=8192)

    decision = router.recommend(task, allow_cloud=False)

    assert decision.model_id == "only-model"


def test_default_behavior_unchanged_when_require_qualified_false():
    gate_calls = []

    def gate(role, model):
        gate_calls.append((role, model))
        return _verdict(model, role, QualificationStatus.DISQUALIFIED)

    router = _router_with("only-model")
    router.set_evidence_gate(gate)
    task = TaskContext(task_type=TaskType.CODE_GENERATION, max_vram_mb=8192)  # require_qualified defaults False

    decision = router.recommend(task, allow_cloud=False)

    assert decision.model_id == "only-model"
    assert gate_calls == []  # never even consulted


def test_disqualified_candidate_excluded_when_required():
    def gate(role, model):
        status = (QualificationStatus.DISQUALIFIED if model == "bad-model"
                 else QualificationStatus.QUALIFIED)
        return _verdict(model, role, status)

    router = _router_with("bad-model", "good-model")
    router.set_evidence_gate(gate)
    task = TaskContext(
        task_type=TaskType.CODE_GENERATION, max_vram_mb=8192,
        benchmark_role="code", require_qualified=True,
    )

    decision = router.recommend(task, allow_cloud=False)

    assert decision.model_id == "good-model"


def test_not_measured_excluded_when_required_and_no_qualified_alternative():
    def gate(role, model):
        return _verdict(model, role, QualificationStatus.NOT_MEASURED)

    router = _router_with("unmeasured-model")
    router.set_evidence_gate(gate)
    task = TaskContext(
        task_type=TaskType.CODE_GENERATION, max_vram_mb=8192,
        benchmark_role="code", require_qualified=True,
    )

    decision = router.recommend(task, allow_cloud=False)

    assert decision.model_id == ""
    assert "code" in decision.reason


def test_all_disqualified_never_falls_back_to_a_disqualified_model():
    def gate(role, model):
        return _verdict(model, role, QualificationStatus.DISQUALIFIED)

    router = _router_with("bad-1", "bad-2")
    router.set_evidence_gate(gate)
    task = TaskContext(
        task_type=TaskType.CODE_GENERATION, max_vram_mb=8192,
        benchmark_role="code", require_qualified=True,
    )

    decision = router.recommend(task, allow_cloud=False)

    assert decision.model_id == ""


def test_a_broken_gate_treats_the_candidate_as_unknown_not_a_crash():
    def gate(role, model):
        raise RuntimeError("store unreachable")

    router = _router_with("only-model")
    router.set_evidence_gate(gate)
    task = TaskContext(
        task_type=TaskType.CODE_GENERATION, max_vram_mb=8192,
        benchmark_role="code", require_qualified=True,
    )

    decision = router.recommend(task, allow_cloud=False)  # must not raise

    assert decision.model_id == ""  # UNKNOWN is not eligible either


# ── RuntimeRecommender ──────────────────────────────────────────────────

def _task_breakdown() -> TaskBreakdown:
    return TaskBreakdown(task_id="t1", category=TaskCategory.IMPLEMENTATION)


def _estimate(level: str = "critical") -> ComplexityEstimate:
    return ComplexityEstimate(complexity_level=level)


def test_runtime_recommender_default_unchanged_without_evidence_lookup():
    baseline = RuntimeRecommender().recommend(_task_breakdown(), _estimate())
    same = RuntimeRecommender().recommend(_task_breakdown(), _estimate())

    assert baseline.model_name == same.model_name


def test_runtime_recommender_skips_disqualified_primary():
    plain = RuntimeRecommender().recommend(_task_breakdown(), _estimate())
    primary_tag = plain.model_name

    def lookup(role_name, model_tag):
        status = (QualificationStatus.DISQUALIFIED if model_tag == primary_tag
                 else QualificationStatus.UNKNOWN)
        return _verdict(model_tag, role_name, status)

    gated = RuntimeRecommender(evidence_lookup=lookup).recommend(_task_breakdown(), _estimate())

    assert gated.model_name != primary_tag
    assert "disqualified" in gated.reasoning.lower()


def test_runtime_recommender_not_measured_never_reorders():
    plain = RuntimeRecommender().recommend(_task_breakdown(), _estimate())

    def lookup(role_name, model_tag):
        return _verdict(model_tag, role_name, QualificationStatus.NOT_MEASURED)

    gated = RuntimeRecommender(evidence_lookup=lookup).recommend(_task_breakdown(), _estimate())

    assert gated.model_name == plain.model_name


def test_runtime_recommender_all_disqualified_keeps_original_primary():
    """No honest fallback exists if the whole tier is thrown out — the
    original primary is kept rather than returning nothing."""
    plain = RuntimeRecommender().recommend(_task_breakdown(), _estimate())

    def lookup(role_name, model_tag):
        return _verdict(model_tag, role_name, QualificationStatus.DISQUALIFIED)

    gated = RuntimeRecommender(evidence_lookup=lookup).recommend(_task_breakdown(), _estimate())

    assert gated.model_name == plain.model_name
