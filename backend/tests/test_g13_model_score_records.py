"""G-13 — deux dimensions sur cinq de `compute_model_score` étaient
inertes : `AdaptiveRouter._get_records_for_task` rendait `[]` en dur quel
que soit l'historique réel, si bien que `compute_model_score`/
`predict_success_probability` calculaient toujours sur un historique
vide. `_compute_speed_score` s'est avéré déjà correct (HOS-065) — la
ligne de la roadmap l'annonçant à 0,000 était stale, seule la doc a été
corrigée.

Ces tests pincent le vrai chemin : `ModelProfiler.get_records_for_task`
(la nouvelle pioche par type de tâche), son branchement dans
`AdaptiveRouter`, le filtrage par `model_id` dans `ModelPredictor` (sans
lui, l'historique d'un modèle contaminerait la note d'un autre), et la
persistance qui fait survivre l'historique à un redémarrage.
"""
from __future__ import annotations

import pytest

from backend.model_intelligence.model_intelligence_models import (
    ModelPerformanceRecord,
    ModelProfile,
    TaskContext,
    TaskType,
)
from backend.model_intelligence.model_profiler import ModelProfiler


@pytest.fixture
def racine_jetable(tmp_path, monkeypatch):
    """Isole `db/model_performance_history.json` du reste de la suite —
    même pattern que test_mise_a_jour.py's `etat` fixture."""
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    import backend.core.etat as etat_module

    etat_module.racine.cache_clear()
    yield tmp_path
    etat_module.racine.cache_clear()


def _record(model_id: str, task_type: TaskType, *, success: bool = True) -> ModelPerformanceRecord:
    return ModelPerformanceRecord(
        model_id=model_id, task_type=task_type, duration_ms=1000,
        tokens_used=100, success=success,
    )


def test_get_records_for_task_returns_real_history_not_everything():
    profiler = ModelProfiler()
    profiler.register_model(ModelProfile(model_id="m1", name="m1"))
    profiler.update_performance(_record("m1", TaskType.CODE_GENERATION))
    profiler.update_performance(_record("m1", TaskType.CHAT))

    records = profiler.get_records_for_task(TaskType.CODE_GENERATION)

    assert [r.task_type for r in records] == [TaskType.CODE_GENERATION]


def test_adaptive_router_no_longer_hardcodes_an_empty_history():
    """The bug: `_get_records_for_task` returned `[]` unconditionally, so
    every recommendation scored quality/reliability on nothing."""
    from backend.model_intelligence.adaptive_router import AdaptiveRouter

    router = AdaptiveRouter()
    router._profiler.register_model(ModelProfile(model_id="m1", name="m1"))
    router._profiler.update_performance(_record("m1", TaskType.DEBUG))

    records = router._get_records_for_task(TaskType.DEBUG)

    assert len(records) == 1
    assert records[0].model_id == "m1"


def test_rank_models_does_not_mix_one_models_history_into_another():
    """Regression for the fix alongside G-13: `get_records_for_task` pulls
    by task_type across *all* candidates, so a caller feeding the raw list
    to a per-profile score would average one model's quality from every
    other candidate's runs. `ModelPredictor.rank_models` must filter by
    `model_id` before scoring."""
    from backend.model_intelligence.model_predictor import ModelPredictor

    good = ModelProfile(model_id="good", name="good", tokens_per_second=10.0)
    bad = ModelProfile(model_id="bad", name="bad", tokens_per_second=10.0)
    records = (
        [_record("good", TaskType.ANALYSIS, success=True) for _ in range(5)]
        + [_record("bad", TaskType.ANALYSIS, success=False) for _ in range(5)]
    )

    ranked = ModelPredictor().rank_models(
        [good, bad], records, TaskContext(task_type=TaskType.ANALYSIS)
    )

    scores = {r["model_id"]: r["confidence"] for r in ranked}
    assert scores["good"] > scores["bad"]


def test_performance_history_survives_a_restart(racine_jetable):
    """`charger_historique_persiste` (only called by the real shared
    instance in routes.py) round-trips through disk so
    `tokens_per_second`/`historical_success_rate` don't reset to zero
    every time a profile is rebuilt from PREDEFINED_MODELS."""
    first = ModelProfiler()
    first.register_model(ModelProfile(model_id="m1", name="m1"))
    first.charger_historique_persiste()
    first.update_performance(_record("m1", TaskType.REASONING))

    second = ModelProfiler()
    second.register_model(ModelProfile(model_id="m1", name="m1"))
    second.charger_historique_persiste()

    records = second.get_records_for_task(TaskType.REASONING)
    assert len(records) == 1
    assert records[0].model_id == "m1"


def test_bare_profiler_construction_never_touches_disk(racine_jetable):
    """Same reasoning as `appliquer_depuis_le_magasin`: most callers
    (tests, other adapters) build a bare `ModelProfiler()` and must never
    read or write the shared on-disk history — only the one real shared
    instance (`routes._get_profiler()`) opts in."""
    profiler = ModelProfiler()
    profiler.register_model(ModelProfile(model_id="m1", name="m1"))
    profiler.update_performance(_record("m1", TaskType.GENERAL))

    assert not (racine_jetable / "db" / "model_performance_history.json").exists()
