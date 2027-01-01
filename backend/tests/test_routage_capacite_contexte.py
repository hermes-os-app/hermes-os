"""Un modèle trop petit pour la fenêtre exigée n'est jamais servi.

## L'incident (smoke test navigateur du 2026-10-07)

Des tâches confiées à Hermes Agent partaient sur `lfm2.5-2.6b-125k` servi
à 32 768 et sur `lightonocr-2-1b`, plafonné à 8 192 par le catalogue.
L'agent refusait — « has a context window of 32,768 tokens, which is below
the minimum 64,000 required by Hermes Agent » —, le message coupé en
« context\\r\\nwindow » échappait à la taxonomie, la cause tombait en
`inconnue` et la mission reprenait à l'identique : « nouvelle tentative —
inconnue ».

Les tests ci-dessous suivent la chaîne réparée : exigence → candidats
compatibles → modèle admis → exécution, ou `NO_COMPATIBLE_MODEL` avant
tout bail et toute inférence.

Les catalogues synthétiques remplacent `llamacpp_catalog._catalog` : ils
fixent les plafonds que le test affirme, au lieu de dépendre des GGUF
présents sur une machine. Un test lit le vrai `config/models.yaml`, parce
que c'est lui qui portait l'incident.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from backend.execution.task_executor import RealTaskExecutor, RuntimeUnavailableError
from backend.execution.resultat_de_tache import ModeleIncompatibleError
from backend.model_intelligence.model_intelligence_models import ModelProfile
from backend.runs.registre import Cause
from backend.runs.taxonomie import classer, remede
from backend.runtime import capacite_contexte as cc

REQUIS = ModelProfile.AGENTIC_MIN_CONTEXT

CATALOGUE = {
    "petit-8k": {"gguf": "x.gguf", "context": 8192},
    "moyen-32k": {"gguf": "x.gguf", "context": 32768},
    # Le cas de `lfm2.5-2.6b-125k` : un rôle à 32 768, un plafond à 128 000.
    "role-32k-plafond-128k": {"gguf": "x.gguf", "context": 32768, "context_max": 128000},
    "grand-128k": {"gguf": "x.gguf", "context": 131072},
    "agent-au-plafond": {"gguf": "x.gguf", "context": 32768, "context_max": 128000,
                         "contexte_agent": 128000},
    "absent-128k": {"gguf": "x.gguf", "context": 131072, "available": False,
                    "reason": "GGUF non téléchargé"},
}


@pytest.fixture
def catalogue(monkeypatch):
    from backend.runtime import llamacpp_catalog

    monkeypatch.setattr(llamacpp_catalog, "_catalog", lambda: CATALOGUE)
    return CATALOGUE


class _Agent:
    """Tient la place de Hermes Agent : note ce qu'il reçoit, ne lance rien."""

    def __init__(self) -> None:
        self.appels: list[tuple[str, int | None]] = []

    def producteur(self, _self_executeur, *_a, **_k):
        async def _chat(*, messages, model, num_ctx=None, **_):
            self.appels.append((model, num_ctx))
            return SimpleNamespace(content="fait", metadata={"model": model,
                                                             "provider": "hermes-agent"})
        return _chat


def _executeur(monkeypatch, routé: str, repli: str, *, verdicts=None):
    agent = _Agent()
    monkeypatch.setattr(RealTaskExecutor, "_hermes_agent_chat_for", agent.producteur)
    ex = RealTaskExecutor(
        chat=None, model_for=lambda _t: routé, default_model=routé,
        num_ctx_for=lambda _t: 32768,
        agentic_capable_for=lambda m: (verdicts or {}).get(m),
        agentic_fallback_model=repli,
    )
    baux: list[tuple[str, int | None]] = []
    monkeypatch.setattr(ex, "_construire_le_lease",
                        lambda m, _tt, ctx, **_k: baux.append((m, ctx)) or None)
    monkeypatch.setattr(ex, "_persist_artifact", lambda *_a, **_k: None)
    return ex, agent, baux


def _tache():
    return SimpleNamespace(task_id="t1", title="Analyser le module", description="",
                           task_type="analysis", mission_id="m1",
                           assigned_runtime="hermes-agent")


# ═══ A — la capacité contre l'exigence ═══════════════════════════════

@pytest.mark.parametrize("tag", ["petit-8k", "moyen-32k"])
def test_A_un_plafond_sous_l_exigence_est_refuse(catalogue, tag):
    verdict = cc.evaluer(tag, REQUIS)
    assert not verdict.compatible
    assert verdict.code == cc.MODEL_CONTEXT_INSUFFICIENT
    assert verdict.disponible < REQUIS and verdict.num_ctx is None


def test_A_un_plafond_de_128k_est_accepte_et_servi_a_son_plafond(catalogue):
    verdict = cc.evaluer("grand-128k", REQUIS, num_ctx_demande=32768)
    assert verdict.compatible and verdict.num_ctx == 131072


def test_A_le_num_ctx_du_role_ne_rend_pas_un_modele_incompatible(catalogue):
    """Le faux échec de l'incident : 32 768 venait du **rôle**, le tag en
    sert 128 000. Il fallait le servir plus grand, pas le refuser."""
    verdict = cc.evaluer("role-32k-plafond-128k", REQUIS, num_ctx_demande=32768)
    assert verdict.compatible and verdict.num_ctx == 128000


def test_A_un_num_ctx_plus_grand_que_l_exigence_est_conserve(catalogue):
    verdict = cc.evaluer("grand-128k", REQUIS, num_ctx_demande=131072)
    assert verdict.num_ctx == 131072


def test_A_le_vrai_catalogue_porte_l_incident():
    """`config/models.yaml` tel quel : l'OCR à 8 192 est refusé, le
    2,6 Md dont le rôle sert 32 768 est servi à son plafond — décision de
    l'opérateur du 2026-10-07 (`contexte_agent: 128000`) : son usage courant
    est le résumé sur CPU, et confié à l'agent il prend toute sa fenêtre."""
    ocr = cc.evaluer("lightonocr-2-1b", REQUIS, 8192)
    # Amendé le 2026-10-31 : le 2,6 Md (résumé CPU) est retiré du catalogue ; le même contrat se lit sur Spark, dont le
    # rôle `chat_long` demande 32 768 : servi à son plafond de 524 288, jamais au réglage plus petit du rôle.
    # Amendé le 2026-11-13 : Spark archivé (tri du SSD) ; Gyro, qui reprend `chat_long`, porte le même contrat à 262 144.
    # Amendé le 2026-12-29 : Gyro a quitté le disque ; Swift-Heretic 262k porte le même contrat.
    leger = cc.evaluer("swift-heretic-35b-262k", REQUIS, 32768)
    assert not ocr.compatible and ocr.disponible == 8192
    assert leger.compatible and leger.num_ctx == 262144


def test_A_l_executeur_sert_et_reserve_au_contexte_exige(catalogue, monkeypatch):
    ex, agent, baux = _executeur(monkeypatch, "role-32k-plafond-128k", "grand-128k")
    try:
        sortie = ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [("role-32k-plafond-128k", 128000)]
    assert baux == [("role-32k-plafond-128k", 128000)], (
        "le bail se réservait au num_ctx du rôle, pas au contexte servi")
    assert sortie.model == "role-32k-plafond-128k"


# ═══ B — aucun modèle compatible ═════════════════════════════════════

def test_B_aucun_compatible_rien_ne_part(catalogue, monkeypatch):
    ex, agent, baux = _executeur(monkeypatch, "petit-8k", "moyen-32k")
    try:
        with pytest.raises(ModeleIncompatibleError) as erreur:
            ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [] and baux == [], "un modèle incompatible a été engagé"
    message = str(erreur.value)
    assert "NO_COMPATIBLE_MODEL" in message and str(REQUIS) in message
    assert "petit-8k" in message and "8192" in message
    assert "moyen-32k" in message and "32768" in message
    assert isinstance(erreur.value, RuntimeUnavailableError)


def test_B_la_cause_est_capacite_et_ne_se_reprend_pas(catalogue):
    erreur = ModeleIncompatibleError(REQUIS, [cc.evaluer("petit-8k", REQUIS)])
    classement = classer(str(erreur))
    assert classement.cause is Cause.CAPACITE
    assert remede(classement.cause).reessayer is False


def test_B_le_refus_de_l_agent_lui_meme_ne_se_reprend_pas():
    """Le message réel, coupé en deux lignes comme l'agent le rend."""
    brut = ("Model lfm2.5-2.6b-125k has a context\r\nwindow of 32,768 tokens, "
            "which is below the minimum 64,000 required by Hermes Agent")
    classement = classer(brut)
    assert classement.cause is Cause.CAPACITE
    assert remede(classement.cause).reessayer is False


def test_B_context_window_sur_deux_lignes_n_est_plus_inconnue():
    assert classer("the context\r\nwindow has been exceeded").cause is Cause.CONTEXTE


# ═══ C — le repli ════════════════════════════════════════════════════

def test_C_prefere_incompatible_repli_compatible_engage(catalogue, monkeypatch):
    ex, agent, baux = _executeur(monkeypatch, "petit-8k", "grand-128k")
    try:
        sortie = ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [("grand-128k", 131072)]
    assert baux == [("grand-128k", 131072)]
    capacite = sortie.metadata["capacite_contexte"]
    assert [e["modele"] for e in capacite["ecartes"]] == ["petit-8k"]
    assert sortie.metadata["modele_demande_par_le_routeur"] == "petit-8k"


def test_C_prefere_indisponible_repli_compatible_engage(catalogue, monkeypatch):
    ex, agent, _ = _executeur(monkeypatch, "absent-128k", "grand-128k")
    try:
        ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [("grand-128k", 131072)]


def test_C_un_repli_incompatible_reste_interdit(catalogue, monkeypatch):
    """T-29 substitue le repli à un modèle prouvé incapable ; s'il est
    lui-même trop petit, il n'est pas servi pour autant."""
    ex, agent, _ = _executeur(monkeypatch, "grand-128k", "petit-8k",
                              verdicts={"grand-128k": False, "petit-8k": True})
    try:
        with pytest.raises(ModeleIncompatibleError):
            ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == []


def test_C_le_verdict_agentique_ecarte_un_plafond_trop_petit(monkeypatch):
    """Cause racine n° 1 : hors modèle chargé, la fenêtre servie était
    inconnue, le verdict `None`, et T-29 conservait l'OCR."""
    from backend.core.bootstrap import service_registry as sr

    monkeypatch.setattr(sr, "_runtime_footprint_for", lambda _m: (None, None))
    monkeypatch.setattr("backend.runtime.local_models.capabilities",
                        lambda tag: {"declares_tools": True, "chat_capable": True,
                                     "vision": False, "parameters_b": 1.0,
                                     "supported_context": cc.contexte_max(tag)})
    monkeypatch.setattr("backend.model_intelligence.agentic_probe.measured_success_for",
                        lambda _m: None)
    sr._agentic_capable_cached.cache_clear()  # noqa: SLF001
    try:
        assert sr._agentic_capable_for("lightonocr-2-1b") is False  # noqa: SLF001
        # Chargé à 32 768 pour son rôle, il en sert 128 000 : pas de faux rejet.
        assert sr._agentic_capable_for("lfm2.5-2.6b-125k") is None  # noqa: SLF001
    finally:
        sr._agentic_capable_cached.cache_clear()  # noqa: SLF001


# ═══ Le routeur ══════════════════════════════════════════════════════

def _routeur(profils):
    from backend.model_intelligence.adaptive_router import AdaptiveRouter

    profiler = SimpleNamespace(list_profiles=lambda: profils,
                               get_profile=lambda mid: next(p for p in profils if p.model_id == mid),
                               get_records_for_task=lambda _t: [])
    return AdaptiveRouter(profiler=profiler)


def _profil(tag, vram=1000):
    from backend.model_intelligence.model_intelligence_models import RuntimeBackend

    return ModelProfile(model_id=tag, name=tag, vram_required_mb=vram, context_window=32768,
                        chat_capable=True, available_backends=[RuntimeBackend.LLAMACPP])


def test_routeur_n_offre_jamais_un_modele_trop_petit(catalogue):
    from backend.model_intelligence.model_intelligence_models import TaskContext

    routeur = _routeur([_profil("petit-8k", 100), _profil("grand-128k", 9000)])
    decision = routeur.recommend(TaskContext(max_vram_mb=16000, contexte_requis=REQUIS),
                                 allow_cloud=False)
    assert decision.model_id == "grand-128k"


def test_routeur_plancher_honnete_quand_rien_ne_convient(catalogue):
    from backend.model_intelligence.model_intelligence_models import TaskContext

    routeur = _routeur([_profil("petit-8k"), _profil("moyen-32k")])
    decision = routeur._fallback_decision(TaskContext(contexte_requis=REQUIS))  # noqa: SLF001
    assert decision.model_id == "" and "NO_COMPATIBLE_MODEL" in decision.reason


def test_G_routeur_sans_exigence_inchange(catalogue):
    """Le chemin non agentique (OCR à 8 192 légitime) n'est pas filtré."""
    from backend.model_intelligence.model_intelligence_models import TaskContext

    routeur = _routeur([_profil("petit-8k", 100), _profil("grand-128k", 9000)])
    gardes = routeur._filter_contexte(routeur._profiler.list_profiles(),  # noqa: SLF001
                                      TaskContext())
    assert [p.model_id for p in gardes] == ["petit-8k", "grand-128k"]


# ═══ D / E — Mission et Objectif ═════════════════════════════════════

def _evenements():
    vus: list[tuple[str, dict]] = []

    def on_event(topic, payload=None, **_):
        vus.append((topic, dict(payload or {})))
    return vus, on_event


def test_D_mission_echec_explicite_sans_reprise(catalogue, monkeypatch):
    from backend.execution.execution_models import ExecutionMeta, TaskExecution
    from backend.execution.mission_executor import MissionExecutor

    ex, agent, _ = _executeur(monkeypatch, "petit-8k", "moyen-32k")
    vus, on_event = _evenements()
    moteur = MissionExecutor(task_executor=ex, on_event=on_event)
    meta = ExecutionMeta(mission_id="m-capacite", max_retries_per_task=3)
    sm = moteur.prepare(meta, [TaskExecution(task_id="t1", mission_id="m-capacite",
                                             title="Analyser le module")])
    try:
        resultat = moteur.execute_task(sm, "t1")
    finally:
        ex.close()

    topics = [t for t, _ in vus]
    assert "execution.retry" not in topics, "la mission a repris à l'identique"
    echecs = [p for t, p in vus if t == "execution.failed" and p.get("task_id") == "t1"]
    assert len(echecs) == 1
    assert echecs[0]["cause"] == "capacite"
    assert echecs[0]["abandon"] == "cause non reprenable"
    assert "NO_COMPATIBLE_MODEL" in echecs[0]["detail"]
    assert resultat["status"] == "failed" and agent.appels == []


def test_E_mission_servie_au_contexte_exige(catalogue, monkeypatch):
    """Le pendant de D quand un modèle convient : la mission est servie au
    contexte que le rôle exige. (Le cas d'un objectif autonome, retiré le
    2026-12-23, passait par le même exécuteur.)"""
    from backend.execution.execution_models import ExecutionMeta, TaskExecution
    from backend.execution.mission_executor import MissionExecutor

    ex, agent, _ = _executeur(monkeypatch, "role-32k-plafond-128k", "grand-128k")
    vus, on_event = _evenements()
    moteur = MissionExecutor(task_executor=ex, on_event=on_event)
    sm = moteur.prepare(ExecutionMeta(mission_id="m-e"),
                        [TaskExecution(task_id="t1", mission_id="m-e", title="Analyser le module")])
    try:
        resultat = moteur.execute_task(sm, "t1")
    finally:
        ex.close()

    assert resultat["status"] == "completed"
    assert agent.appels and all(a == ("role-32k-plafond-128k", 128000) for a in agent.appels)


# ═══ F — observabilité ═══════════════════════════════════════════════

def test_F_routage_et_bascule_portent_la_raison(catalogue, monkeypatch):
    from backend.execution.execution_models import ExecutionMeta, TaskExecution
    from backend.execution.mission_executor import MissionExecutor

    ex, _, _ = _executeur(monkeypatch, "petit-8k", "grand-128k")
    vus, on_event = _evenements()
    moteur = MissionExecutor(task_executor=ex, on_event=on_event)
    sm = moteur.prepare(ExecutionMeta(mission_id="m-f"),
                        [TaskExecution(task_id="t1", mission_id="m-f", title="Analyser")])
    try:
        moteur.execute_task(sm, "t1")
    finally:
        ex.close()

    routage = next(p for t, p in vus if t == "execution.routage")
    assert routage["modele"] == "grand-128k" and routage["modele_demande"] == "petit-8k"
    assert (routage["contexte_requis"], routage["contexte_max"],
            routage["contexte_servi"]) == (REQUIS, 131072, 131072)
    bascule = next(p for t, p in vus if t == "execution.bascule")
    assert "petit-8k" in bascule["resume"] and "8192" in bascule["resume"]


def test_F_le_journal_et_la_projection_relisent_l_echec(catalogue):
    from backend.runs.journal_execution import JournalExecution

    mission = f"m-{uuid.uuid4().hex[:8]}"
    erreur = ModeleIncompatibleError(REQUIS, [cc.evaluer("petit-8k", REQUIS)])
    classement = classer(str(erreur))
    journal = JournalExecution()
    journal.consigner("execution.failed", {
        "mission_id": mission, "task_id": "t1", "detail": str(erreur),
        "cause": classement.cause.value, "indice": classement.indice,
        "remede": remede(classement.cause).explication})
    journal.consigner("execution.routage", {
        "mission_id": mission, "task_id": "t1", "modele": "grand-128k",
        "runtime_servi": "hermes-agent", "contexte_servi": REQUIS,
        "contexte_requis": REQUIS})
    relu = JournalExecution().lire(mission)
    echec = next(e for e in relu if e["type"] == "execution.failed")
    assert "NO_COMPATIBLE_MODEL" in echec["titre"]
    assert echec["donnees"]["cause"] == "capacite"
    routage = next(e for e in relu if e["type"] == "execution.routage")
    assert f"contexte servi {REQUIS}" in routage["titre"]


# ═══ G — pas de faux rejet ═══════════════════════════════════════════

def test_G_capacite_inconnue_n_est_pas_refusee(catalogue):
    """Un tag Ollama n'a pas d'entrée llama.cpp : on ne refuse pas sur une
    donnée absente, et le contexte demandé reste celui du routeur."""
    verdict = cc.evaluer("qwen3.5:9b-128k", REQUIS, num_ctx_demande=131072)
    assert verdict.compatible and verdict.disponible is None
    assert verdict.num_ctx == 131072


def test_G_un_modele_compatible_route_n_est_pas_remplace(catalogue, monkeypatch):
    ex, agent, _ = _executeur(monkeypatch, "grand-128k", "role-32k-plafond-128k")
    try:
        sortie = ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [("grand-128k", 131072)]
    assert sortie.metadata["capacite_contexte"]["ecartes"] == []


def test_G_un_chat_injecte_garde_la_demande_du_routeur(catalogue):
    """Hors Hermes Agent (runtime local explicite, `chat` injecté), aucune
    exigence d'agent ne s'applique à l'appel."""
    recus = []

    async def chat(*, messages, model, num_ctx=None, **_):
        recus.append((model, num_ctx))
        return SimpleNamespace(content="ok", metadata={"model": model})

    ex = RealTaskExecutor(chat=chat, model_for=lambda _t: "petit-8k",
                          default_model="petit-8k", num_ctx_for=lambda _t: 8192)
    try:
        ex.execute(SimpleNamespace(task_id="t", title="OCR", description="",
                                   task_type="ocr", assigned_runtime="ollama"))
    finally:
        ex.close()
    assert recus == [("petit-8k", 8192)]


# ═══ Ce que le smoke test réel a encore montré ═══════════════════════

def test_C_un_modele_impose_trop_petit_reste_nomme_dans_la_bascule(catalogue, monkeypatch):
    """Smoke test réel, `HERMES_MISSION_MODEL=lightonocr-2-1b` : T-29 l'avait
    déjà remplacé (verdict `False` par sa fenêtre), et la bascule disait
    « engagé » sans dire pourquoi."""
    monkeypatch.setenv("HERMES_MISSION_MODEL", "petit-8k")
    ex, agent, _ = _executeur(monkeypatch, "grand-128k", "role-32k-plafond-128k",
                              verdicts={"petit-8k": False})
    try:
        sortie = ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == [("role-32k-plafond-128k", 128000)]
    ecartes = sortie.metadata["capacite_contexte"]["ecartes"]
    assert [(e["modele"], e["code"]) for e in ecartes] == [
        ("petit-8k", cc.MODEL_CONTEXT_INSUFFICIENT)]


def test_B_impose_et_repli_trop_petits_tous_deux_nommes(catalogue, monkeypatch):
    monkeypatch.setenv("HERMES_MISSION_MODEL", "petit-8k")
    ex, agent, _ = _executeur(monkeypatch, "grand-128k", "moyen-32k",
                              verdicts={"petit-8k": False})
    try:
        with pytest.raises(ModeleIncompatibleError) as erreur:
            ex.execute(_tache())
    finally:
        ex.close()
    assert agent.appels == []
    assert "petit-8k" in str(erreur.value) and "moyen-32k" in str(erreur.value)


@pytest.mark.parametrize("message", [
    # `execution_lease.BailRefuse`, mot pour mot, tel que le smoke test l'a
    # vu tomber en « nouvelle tentative — inconnue ».
    "lfm2.5-8b-a1b-128k : llama-server sert ornith-1.5-9b-mtp-192k pour "
    "« routines_agent » (bail 69438ec4a722) — le basculer interromprait cette "
    "exécution ; attente de 20 s expirée",
    "réservation refusée pour 'gpt-oss-20b-128k' (12.40 Gio) : pas de place",
])
def test_un_refus_de_bail_est_une_ressource_qui_attend(message):
    classement = classer(message)
    assert classement.cause is Cause.RESSOURCE
    soin = remede(classement.cause)
    assert soin.reessayer is True and soin.attendre_s > 0


def test_D_une_mission_dont_les_nœuds_restants_sont_bloques_est_terminee():
    """Smoke test réel, cas `NO_COMPATIBLE_MODEL` : cinq tâches en échec et
    la validation finale `BLOCKED` laissaient la mission `running` pour
    toujours — la vue la disait « interrompue », reprenable, alors qu'une
    reprise retomberait sur le même refus."""
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.mission_models import (
        Mission, MissionEdge, MissionNode, MissionStatus, NodeStatus)

    graphe = GraphExecutor(execute_node=lambda _n: False)
    mission = Mission(title="Capacité", objective="rien ne tient")
    graphe.build_graph(mission, [MissionNode(node_id="a", title="A"),
                                 MissionNode(node_id="b", title="B")],
                       [MissionEdge(source_id="a", target_id="b")])
    graphe.start_mission(mission)
    for _ in range(4):
        if graphe.execute_step(mission) == 0:
            break
    statuts = {n.node_id: n.status for n in mission.nodes}
    assert statuts == {"a": NodeStatus.FAILED, "b": NodeStatus.BLOCKED}
    assert mission.status is MissionStatus.FAILED


def test_A_un_contexte_d_agent_au_catalogue_est_servi_tel_quel(catalogue):
    """Le choix de l'opérateur, par modèle, et seulement pour l'agent : hors
    agent (aucune exigence), le rôle garde sa fenêtre."""
    agent = cc.evaluer("agent-au-plafond", REQUIS, num_ctx_demande=32768)
    hors_agent = cc.evaluer("agent-au-plafond", 0, num_ctx_demande=32768)
    assert agent.num_ctx == 128000
    assert hors_agent.num_ctx == 32768
    # Sans `contexte_agent`, la fenêtre maximale du tag est servie (2026-10-22), pas l'exigence.
    assert cc.evaluer("grand-128k", REQUIS, 32768).num_ctx == 131072


def test_les_deux_appels_au_routeur_portent_l_exigence_de_l_agent(monkeypatch):
    """Smoke test réel : la décision initiale filtrait la fenêtre, mais
    l'alternative d'une reprise (`_local_fallback_for`) non — `lightonocr-2-1b`
    était proposé en tentative 2. Les deux points d'entrée, même exigence."""
    from backend.core.bootstrap import service_registry
    from backend.model_intelligence import routes as mi_routes

    exigences: list[tuple[str, object]] = []

    class _Routeur:
        def recommend_for_text(self, title, *, allow_cloud=True, contexte_requis=None, **_):
            exigences.append(("reprise" if allow_cloud is False else "decision",
                              contexte_requis))
            return SimpleNamespace(model_id="m", num_ctx=65536,
                                   runtime=SimpleNamespace(value="hermes-agent"))

    class _Conteneur:
        def get(self, cle):
            return SimpleNamespace(scoped=lambda _s: None) if cle == "event_dispatcher" else None

    monkeypatch.setattr(mi_routes, "_get_router", lambda: _Routeur())
    executeur = service_registry._make_task_executor(_Conteneur())
    tache = SimpleNamespace(task_id="t", title="analyser", task_type="analysis")
    executeur._model_for(tache)
    executeur._local_fallback_for(tache)
    assert sorted(exigences) == [("decision", REQUIS), ("reprise", REQUIS)]


def test_un_agent_n_est_jamais_servi_a_l_estimation_de_sa_tache(catalogue):
    """Incident fact_5fc1b42e3c38 (2026-10-22) : Saluki, tag 128k, chargé à 65 536 parce que l'exigence
    valait le plancher. UI_REVIEW a dépassé la fenêtre en 7 messages (68 013 jetons) et la compaction
    n'avait rien à résumer : le tour est parti sans verdict. Quelle que soit la fenêtre demandée ou
    exigée, l'agent reçoit le plafond du tag."""
    for demande in (None, 8192, 32768, REQUIS, 131072):
        assert cc.evaluer("grand-128k", REQUIS, num_ctx_demande=demande).num_ctx == 131072


def test_un_prompt_de_300k_tient_de_nouveau_au_bout_de_la_chaine():
    """2026-10-31 : Spark-X2.6-4B (524288, rappel 3/3 mesuré à 521k) est le seul à tenir un prompt que la fenêtre d'Ornith
    (170k servis) et celle des 27B (128k) refusent ; `chat_long` clôt les chaînes `conversation*` du routage."""
    from backend.runtime import capacite_contexte as c

    # Amendé le 2026-11-13 : Spark archivé (décision de l'opérateur). Gyro, qui tient `chat_long`, s'arrête à 262 144 :
    # un prompt de 300k n'a plus de modèle, et la capacité doit le dire plutôt que de le tronquer.
    # Amendé le 2026-12-29 : Gyro a quitté le disque ; Swift-Heretic 262k a la même fenêtre.
    assert c.evaluer("swift-heretic-35b-262k", 250_000).compatible
    for tag in ("swift-heretic-35b-262k", "ornith-1.5-9b-mtp-192k", "qwen3.8-27b-iq3s-mtp-64k"):
        assert not c.evaluer(tag, 300_000).compatible, tag
    # Amendé le 2026-12-24 : Qwen4 tient `chat_long` (décision de l'opérateur), un million de jetons, rappel 5/5.
    assert c.evaluer("swift-heretic-35b-512k", 300_000).compatible
    import yaml
    from pathlib import Path

    cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "models.yaml").read_text(encoding="utf-8"))
    assert cfg["roles"]["chat_long"]["model"] == "swift-heretic-35b-512k"
    assert cfg["routing"]["conversation"][-1] == "chat_long"
    assert cfg["routing"]["conversation_exigeante"][-1] == "chat_long"
