"""Routage hybride local/cloud des missions et des objectifs (2026-10-16).

Chaque test nomme le défaut qu'il empêche. Avant ce chantier :

* la seule règle de montée vers le cloud était figée dans le routeur
  (« aucun modèle local ne convient ») — aucune stratégie réglable ;
* aucune exécution ne pouvait nommer un modèle, local ou cloud ;
* le repli cloud → local était inconditionnel : impossible d'exiger qu'une
  tâche s'arrête plutôt que de tourner sur un modèle écarté ;
* `/executions` (Mission comme Objectif) ne transportait aucun routage.

Hermétique : faux chats injectés, aucun fournisseur réel. Ce que ces tests
ne prouvent pas : qu'un vrai tour OpenRouter accordé par Aegis réussit
(§9.4, non démontré tant que l'opérateur n'a pas accordé un envoi).
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.execution.task_executor import RealTaskExecutor, RuntimeUnavailableError
from backend.model_intelligence.adaptive_router import AdaptiveRouter, CloudGate
from backend.model_intelligence.model_intelligence_models import ModelProfile, RuntimeBackend
from backend.model_intelligence.model_predictor import ModelPredictor
from backend.model_intelligence.model_profiler import ModelProfiler
from backend.model_intelligence.performance_analyzer import PerformanceAnalyzer
from backend.ral import routage_hybride as rh

CLOUD = "deepseek/deepseek-chat-v3.1:free"


# ── politique ────────────────────────────────────────────────────────


@pytest.fixture
def racine(monkeypatch, tmp_path):
    from backend.core import etat

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    yield tmp_path / "etat"
    etat.racine.cache_clear()


def test_les_defauts_livres_ne_changent_pas_le_comportement_d_avant():
    pol = rh.defauts()
    assert pol.strategie == "local_d_abord" and pol.repli_local is True
    choix = rh.choisir(pol, task_type="reasoning", complexite=0.9)
    assert choix.autoriser_cloud and not choix.preferer_cloud


@pytest.mark.parametrize("strategie,type_,complexite,permis,prefere", [
    ("local_uniquement", "reasoning", 0.9, False, False),
    ("local_d_abord", "reasoning", 0.9, True, False),
    ("hybride", "reasoning", 0.1, True, True),
    ("hybride", "code_generation", 0.9, True, True),
    ("hybride", "code_generation", 0.3, True, False),
    ("cloud_d_abord", "chat", 0.1, True, True),
])
def test_chaque_strategie_dit_si_le_cloud_est_permis_et_prefere(strategie, type_, complexite,
                                                                 permis, prefere):
    pol = rh.valider({"strategie": strategie})
    choix = rh.choisir(pol, task_type=type_, complexite=complexite)
    assert (choix.autoriser_cloud, choix.preferer_cloud) == (permis, prefere), choix.raison
    assert strategie in choix.raison


def test_la_regle_de_contexte_envoie_un_gros_contexte_au_cloud():
    pol = rh.valider({"strategie": "hybride", "types_cloud": [], "complexite_min": 1.0,
                      "contexte_min": 100_000})
    assert rh.choisir(pol, task_type="chat", complexite=0.1, contexte_requis=150_000).preferer_cloud
    assert not rh.choisir(pol, task_type="chat", complexite=0.1, contexte_requis=8_000).preferer_cloud


def test_la_preference_d_une_execution_l_emporte_sur_la_politique():
    pol = rh.valider({"strategie": "cloud_d_abord"})
    locale = rh.choisir(pol, task_type="chat", complexite=0.1,
                        pref=rh.Preference(strategie="local_uniquement"))
    assert not locale.autoriser_cloud and "choisie pour cette exécution" in locale.raison
    nommee = rh.choisir(rh.defauts(), task_type="chat", complexite=0.1,
                        pref=rh.Preference(modele=f"openrouter:{CLOUD}"))
    assert nommee.preferer_cloud and nommee.modele_cloud == f"openrouter:{CLOUD}"
    tag_local = rh.choisir(pol, task_type="chat", complexite=0.1,
                           pref=rh.Preference(modele="qwen3.5:9b-128k"))
    assert not tag_local.autoriser_cloud


@pytest.mark.parametrize("brut,motif", [
    ({"strategie": "tout_cloud"}, "stratégie inconnue"),
    ({"types_cloud": ["magie"]}, "types de tâche"),
    ({"complexite_min": 2}, "entre 0 et 1"),
    ({"repli_local": "oui"}, "vrai ou faux"),
    ({"modele_cloud": "qwen3.5:9b-128k"}, "ne nomme pas un modèle cloud"),
])
def test_un_reglage_invalide_est_refuse_et_dit_pourquoi(brut, motif):
    with pytest.raises(rh.PolitiqueInvalide, match=motif):
        rh.valider(brut)


def test_les_reglages_persistent_et_se_reinitialisent(racine):
    rh.enregistrer({"strategie": "hybride", "repli_local": False})
    fichier = racine / "config" / rh.NOM_REGLAGES
    assert json.loads(fichier.read_text())["strategie"] == "hybride"
    assert fichier.stat().st_mode & 0o777 == 0o600
    assert rh.politique().strategie == "hybride" and rh.politique().repli_local is False
    assert rh.reinitialiser().strategie == "local_d_abord"
    assert rh.politique().strategie == "local_d_abord"


def test_un_fichier_de_reglages_corrompu_retombe_sur_les_defauts(racine):
    (racine / "config").mkdir(parents=True, exist_ok=True)
    (racine / "config" / rh.NOM_REGLAGES).write_text("{tronqué")
    assert rh.politique() == rh.defauts()


# ── routeur ──────────────────────────────────────────────────────────


def _router(*, cloud_ok: bool = True) -> AdaptiveRouter:
    profiler = ModelProfiler()
    profiler._profiles.clear()  # noqa: SLF001
    profiler.register_model(ModelProfile(model_id="qwen3:4b", name="qwen3:4b", vram_required_mb=3000,
                                         available_backends=[RuntimeBackend.OLLAMA]))
    for m in (CLOUD, "autre/modele:free"):
        profiler.register_model(ModelProfile(model_id=m, name=m, vram_required_mb=0,
                                             available_backends=[RuntimeBackend.OPENROUTER]))
    gate = CloudGate(authorized=lambda: cloud_ok, has_quota=lambda: cloud_ok,
                     refresh_catalog=lambda: None)
    return AdaptiveRouter(profiler=profiler, analyzer=PerformanceAnalyzer(),
                          predictor=ModelPredictor(), cloud=gate)


def test_hybride_envoie_une_tache_de_raisonnement_au_cloud_malgre_un_local_viable():
    pol = rh.valider({"strategie": "hybride"})
    d = _router().recommend_for_text("Analyse et raisonne sur ce problème", max_vram_mb=8192,
                                     task_type_hint="reasoning", routage=(pol, rh.Preference()))
    assert d.runtime == RuntimeBackend.OPENROUTER
    assert "routage" in d.reason and "hybride" in d.reason


def test_local_d_abord_garde_le_local_quand_il_convient():
    d = _router().recommend_for_text("Écris une fonction", max_vram_mb=8192,
                                     task_type_hint="reasoning", routage=(rh.defauts(), rh.Preference()))
    assert d.runtime != RuntimeBackend.OPENROUTER


def test_local_uniquement_n_appelle_jamais_le_cloud_meme_sans_local_viable():
    pol = rh.valider({"strategie": "local_uniquement"})
    d = _router().recommend_for_text("x", max_vram_mb=10, routage=(pol, rh.Preference()))
    assert d.runtime != RuntimeBackend.OPENROUTER


def test_le_modele_cloud_prefere_est_retenu_s_il_est_servi():
    pol = rh.valider({"strategie": "cloud_d_abord", "modele_cloud": "openrouter:autre/modele:free"})
    d = _router().recommend_for_text("x", max_vram_mb=8192, routage=(pol, rh.Preference()))
    assert d.model_id == "autre/modele:free"


def test_cloud_d_abord_sans_quota_retombe_sur_le_local():
    pol = rh.valider({"strategie": "cloud_d_abord"})
    d = _router(cloud_ok=False).recommend_for_text("x", max_vram_mb=8192,
                                                   routage=(pol, rh.Preference()))
    assert d.runtime != RuntimeBackend.OPENROUTER


# ── exécuteur : repli et arrêt expliqué ──────────────────────────────


class _Tache:
    def __init__(self) -> None:
        self.task_id, self.node_id, self.title = "t1", "n1", "écrire une fonction"
        self.assigned_agent, self.assigned_runtime = "coder", "ollama"
        self.assigned_skills: list[str] = []
        self.assigned_tools: list[str] = []


class _Reponse:
    def __init__(self, contenu: str, fournisseur: str, **meta) -> None:
        self.content = contenu
        self.metadata = {"provider": fournisseur, **meta}


async def _local(*, messages, model, num_ctx=None, **_):
    return _Reponse("fait en local", "ollama", model=model)


async def _cloud_quota(*, messages, model, num_ctx=None, **_):
    raise RuntimeError("OpenRouter rate limit exceeded (HTTP 429)")


def test_quota_cloud_atteint_la_tache_reprend_en_local_avec_le_meme_prompt():
    vus: list[list] = []

    async def local(*, messages, model, num_ctx=None, **_):
        vus.append(messages)
        return _Reponse("fait en local", "ollama", model=model)

    ex = RealTaskExecutor(chat=local, cloud_chat=_cloud_quota, runtime_for=lambda t: "openrouter",
                          local_fallback_for=lambda t: "qwen3:4b", repli_local_for=lambda t: True)
    sortie = ex.execute(_Tache())
    assert sortie.result == "fait en local" and sortie.model == "qwen3:4b"
    # Le point d'avancement et le contexte : la même tâche, le même prompt.
    assert vus and "écrire une fonction" in str(vus[0])


def test_repli_desactive_la_tache_s_arrete_et_dit_pourquoi():
    appels = {"local": 0}

    async def local(*, messages, model, num_ctx=None, **_):
        appels["local"] += 1
        return _Reponse("ne doit pas servir", "ollama")

    ex = RealTaskExecutor(chat=local, cloud_chat=_cloud_quota, runtime_for=lambda t: "openrouter",
                          local_fallback_for=lambda t: "qwen3:4b", repli_local_for=lambda t: False)
    with pytest.raises(RuntimeUnavailableError, match="repli local est désactivé") as e:
        ex.execute(_Tache())
    assert "429" in str(e.value) and appels["local"] == 0


def test_cloud_injoignable_et_repli_desactive_arrete_avant_tout_appel():
    appels = {"local": 0}

    async def local(*, messages, model, num_ctx=None, **_):
        appels["local"] += 1
        return _Reponse("x", "ollama")

    # Aucun client cloud : l'arbitrage défait la montée ; sans repli permis,
    # la tâche ne doit pas partir en local en silence.
    ex = RealTaskExecutor(chat=local, runtime_for=lambda t: "openrouter",
                          repli_local_for=lambda t: False)
    with pytest.raises(RuntimeUnavailableError, match="la tâche s'arrête"):
        ex.execute(_Tache())
    assert appels["local"] == 0


def test_sans_politique_injectee_le_repli_reste_celui_d_avant():
    ex = RealTaskExecutor(chat=_local, cloud_chat=_cloud_quota, runtime_for=lambda t: "openrouter",
                          local_fallback_for=lambda t: "qwen3:4b")
    assert ex.execute(_Tache()).result == "fait en local"


# ── transport jusqu'aux deux modes ───────────────────────────────────


def test_une_mission_lancee_par_executions_porte_son_routage(monkeypatch):
    from backend.mission import routes as mission_routes
    from backend.runs import routes_executions as re_

    recu: dict = {}

    async def create_mission(corps):
        recu.update(corps)
        return {"mission_id": "m1", "nodes": []}

    monkeypatch.setattr(mission_routes, "create_mission", create_mission)
    monkeypatch.setattr(re_, "_projection", lambda cle: {"id": cle})
    demande = re_.NouvelleExecution(mode="mission", texte="Fais X",
                                    routage={"strategie": "hybride", "modele": ""})
    asyncio.run(re_.creer(demande))
    assert recu["metadata"] == {"routage": {"strategie": "hybride", "modele": ""}}


def test_un_routage_invalide_est_refuse_a_l_entree():
    from fastapi import HTTPException

    from backend.runs import routes_executions as re_

    with pytest.raises(HTTPException) as e:
        asyncio.run(re_.creer(re_.NouvelleExecution(mode="mission", texte="x",
                                                    routage={"strategie": "partout"})))
    assert e.value.status_code == 422


def test_la_politique_se_lit_et_se_regle_par_l_api(racine):
    from fastapi import HTTPException

    from backend.runs import routes_executions as re_

    lu = asyncio.run(re_.routage_lire())
    assert lu["politique"]["strategie"] == "local_d_abord"
    assert set(lu["strategies"]) == set(rh.STRATEGIES) and "ouvert" in lu["cloud"]
    asyncio.run(re_.routage_regler({"strategie": "cloud_d_abord", "repli_local": True}))
    assert asyncio.run(re_.politique())["strategie_routage"] == "cloud_d_abord"
    with pytest.raises(HTTPException):
        asyncio.run(re_.routage_regler({"strategie": "n_importe"}))
    assert asyncio.run(re_.routage_reinitialiser())["politique"]["strategie"] == "local_d_abord"


def test_l_executeur_de_production_relit_le_routage_de_la_mission(monkeypatch):
    """Le câblage réel (`_make_task_executor`) : la politique atteint le
    routeur, un modèle nommé l'emporte, un cloud nommé demande la montée,
    et la politique de repli est branchée."""
    from backend.core.bootstrap import service_registry
    from backend.mission import routes as mission_routes
    from backend.mission.mission_models import Mission
    from backend.model_intelligence import routes as mi_routes

    recus: list = []

    class _Decision:
        model_id, num_ctx = "m-routeur", 32768

        class runtime:  # noqa: N801
            value = "hermes-agent"

    class _Routeur:
        def recommend_for_text(self, title, **kw):
            recus.append(kw.get("routage"))
            return _Decision()

    class _Conteneur:
        def get(self, cle):
            if cle == "event_dispatcher":
                class D:
                    def scoped(self, _s):
                        return self
                return D()
            return None

    missions = {"mloc": Mission(title="a"), "mcloud": Mission(title="b"), "mlibre": Mission(title="c")}
    missions["mloc"].metadata["routage"] = {"strategie": "", "modele": "qwen3.5:9b-128k"}
    missions["mcloud"].metadata["routage"] = {"strategie": "", "modele": f"openrouter:{CLOUD}"}
    missions["mlibre"].metadata["routage"] = {"strategie": "hybride", "modele": ""}
    monkeypatch.setattr(mission_routes, "get_mission_by_id", lambda mid: missions.get(mid))
    monkeypatch.setattr(mi_routes, "_get_router", lambda: _Routeur())
    ex = service_registry._make_task_executor(_Conteneur())  # noqa: SLF001

    class _T:
        def __init__(self, mid):
            self.task_id, self.title, self.task_type, self.mission_id = f"t-{mid}", "tâche", "", mid

    assert ex._model_for(_T("mloc")) == "qwen3.5:9b-128k"  # noqa: SLF001
    assert ex._runtime_for(_T("mloc")) == "hermes-agent"  # noqa: SLF001
    assert ex._runtime_for(_T("mcloud")) == "openrouter"  # noqa: SLF001
    assert ex._model_for(_T("mlibre")) == "m-routeur"  # noqa: SLF001
    pol, pref = recus[-1]
    assert isinstance(pol, rh.Politique) and pref.strategie == "hybride"
    assert ex._repli_local_permis(_T("mlibre")) is rh.politique().repli_local  # noqa: SLF001
