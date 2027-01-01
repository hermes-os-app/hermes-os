"""Le modèle de rôle du plan l'emporte quand rien de mesuré ne le contredit.

Incident du 2026-10-07 (objectif « site vitrine Hermes OS ») : magasin de
bancs vide, aucun `task_scores`. Le classement ne disposait que du débit
enregistré : lfm2.5-8b (0,78) battait le 27B (0,45, débit jamais mesuré)
sur tous les types de tâche. Le planificateur avait pourtant recommandé le
27B pour chaque nœud — recommandation transportée dans `assigned_runtime`,
lue comme un runtime par l'exécuteur, et perdue. Toute la mission a tourné
sur lfm2.5 : six tâches « terminées », aucun appel d'outil, workspace vide.
"""
from __future__ import annotations

from backend.model_intelligence.adaptive_router import AdaptiveRouter
from backend.model_intelligence.model_intelligence_models import (
    ModelProfile,
    RuntimeBackend,
    TaskContext,
    TaskType,
)
from backend.model_intelligence.model_profiler import ModelProfiler


def _router(**scores: dict) -> AdaptiveRouter:
    profiler = ModelProfiler()
    profiler._profiles = {}  # noqa: SLF001 — seuls les deux candidats du test
    profiler.register_model(ModelProfile(
        model_id="rapide", name="rapide", vram_required_mb=11_000, tokens_per_second=500.0,
        available_backends=[RuntimeBackend.LLAMACPP], chat_capable=True,
        task_scores=dict(scores.get("rapide", {}))))
    profiler.register_model(ModelProfile(
        model_id="lourd", name="lourd", vram_required_mb=14_500, tokens_per_second=0.0,
        available_backends=[RuntimeBackend.LLAMACPP], chat_capable=True,
        task_scores=dict(scores.get("lourd", {}))))
    return AdaptiveRouter(profiler=profiler)


def _tache(prefere: str | None, vram: int = 16_000) -> TaskContext:
    return TaskContext(task_type=TaskType.CODE_GENERATION, max_vram_mb=vram, modele_prefere=prefere)


def test_sans_mesure_le_classement_seul_choisit_le_plus_rapide() -> None:
    # Le constat, conservé : c'est ce que la préférence corrige.
    assert _router().recommend(_tache(None), allow_cloud=False).model_id == "rapide"


def test_sans_mesure_le_modele_du_plan_l_emporte() -> None:
    decision = _router().recommend(_tache("lourd"), allow_cloud=False)
    assert decision.model_id == "lourd"
    assert "modèle de rôle du plan" in decision.reason
    assert [a["model_id"] for a in decision.alternatives] == ["rapide"]


def test_une_note_mesuree_rend_la_main_au_classement() -> None:
    router = _router(rapide={TaskType.CODE_GENERATION.value: 0.9})
    assert router.recommend(_tache("lourd"), allow_cloud=False).model_id == "rapide"


def test_un_modele_du_plan_qui_ne_tient_pas_n_est_pas_impose() -> None:
    assert _router().recommend(_tache("lourd", vram=12_000), allow_cloud=False).model_id == "rapide"


def test_un_modele_du_plan_inconnu_est_ignore() -> None:
    assert _router().recommend(_tache("absent"), allow_cloud=False).model_id == "rapide"


# ── Le modèle du plan arrive jusqu'à la tâche, et y survit ─────────────
# `assigned_runtime` le portait, mais `MissionExecutor` le réécrit avec le
# runtime du coordinateur avant que le routeur ne le lise.

def test_le_noeud_transmet_son_modele_dans_un_champ_que_l_assignation_ne_touche_pas() -> None:
    from types import SimpleNamespace

    from backend.mission.mission_models import MissionNode
    from backend.mission.node_execution import make_node_executor

    vues: list = []

    class _Controleur:
        def start(self, meta, tasks):
            vues.extend(tasks)
            raise RuntimeError("arrêt du test après construction de la tâche")

        def __getattr__(self, nom):
            return lambda *a, **k: SimpleNamespace()

    noeud = MissionNode(node_id="n1", title="Créer index.html", type="implementation",
                        preferred_runtime="qwen3.8-27b-iq3s-mtp-64k")
    make_node_executor(_Controleur())(noeud)
    assert vues, "la tâche n'a pas été construite"
    tache = vues[0]
    assert tache.modele_prefere == "qwen3.8-27b-iq3s-mtp-64k"
    tache.assigned_runtime = "hermes-agent"  # ce que fait l'assignation
    assert tache.modele_prefere == "qwen3.8-27b-iq3s-mtp-64k"


def test_la_reprise_porte_aussi_le_modele_du_plan(monkeypatch) -> None:
    """Run 8 du 2026-10-07 : le tour du 27B a été coupé par une échéance
    juste après avoir écrit `js/main.js` ; la reprise, classée sur la seule
    vitesse, est partie sur lfm2.5. La décision initiale et la reprise
    portent désormais la même préférence."""
    from types import SimpleNamespace

    from backend.core.bootstrap import service_registry
    from backend.model_intelligence import routes as mi_routes

    vus: list = []

    class _Routeur:
        _profiler = SimpleNamespace(get_profile=lambda tag: object())

        def recommend_for_text(self, title, *, allow_cloud=True, modele_prefere=None, **_):
            vus.append(("reprise" if allow_cloud is False else "decision", modele_prefere))
            return SimpleNamespace(model_id="m", num_ctx=65536,
                                   runtime=SimpleNamespace(value="hermes-agent"))

    class _Conteneur:
        def get(self, cle):
            return SimpleNamespace(scoped=lambda _s: None) if cle == "event_dispatcher" else None

    monkeypatch.setattr(mi_routes, "_get_router", lambda: _Routeur())
    executeur = service_registry._make_task_executor(_Conteneur())
    tache = SimpleNamespace(task_id="t", title="Créer js/main.js", task_type="implementation",
                            modele_prefere="qwen3.8-27b-iq3s-mtp-64k")
    executeur._model_for(tache)
    executeur._local_fallback_for(tache)
    assert sorted(vus) == [("decision", "qwen3.8-27b-iq3s-mtp-64k"),
                           ("reprise", "qwen3.8-27b-iq3s-mtp-64k")]
