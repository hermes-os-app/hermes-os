"""« Succès ∅ » ne compte plus un modèle jamais lancé comme un échec.

Incident nommé (tour des vues, 2026-09-28) : la Flotte affichait « Succès
∅ 36 % » — 40 runs réels, tous réussis, sur 4 modèles, moyennés avec 7
modèles jamais essayés notés 0 %. Un chiffre qui ne mesurait rien.
"""
from __future__ import annotations

from backend.model_intelligence.model_intelligence_models import (
    ModelArchitecture,
    ModelPerformanceRecord,
    ModelProfile,
    Quantization,
    TaskType,
)
from backend.model_intelligence.model_profiler import ModelProfiler


def _profileur(*ids: str) -> ModelProfiler:
    p = ModelProfiler()
    p._profiles.clear()
    for i in ids:
        p.register_model(ModelProfile(
            model_id=i, name=i, architecture=ModelArchitecture.OTHER,
            vram_required_mb=100, context_window=8192, available_backends=[],
            recommended_quantization=Quantization.NONE))
    return p


def _run(p: ModelProfiler, model_id: str, ok: bool) -> None:
    p.update_performance(ModelPerformanceRecord(
        model_id=model_id, task_type=TaskType.REASONING, duration_ms=10,
        tokens_used=5, success=ok))


def test_unrun_models_do_not_drag_the_average_down():
    p = _profileur("lance", "jamais-1", "jamais-2")
    _run(p, "lance", True)
    stats = p.get_stats()
    assert stats["average_success_rate"] == 1.0
    assert stats["measured_models"] == 1


def test_no_run_at_all_is_not_measured_rather_than_zero():
    stats = _profileur("a", "b").get_stats()
    assert stats["average_success_rate"] is None
    assert stats["measured_models"] == 0


def test_real_failures_still_count():
    p = _profileur("a", "b")
    _run(p, "a", True)
    _run(p, "b", False)
    assert p.get_stats()["average_success_rate"] == 0.5
