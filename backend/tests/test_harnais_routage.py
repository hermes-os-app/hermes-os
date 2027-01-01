"""Le chat servi par Hermes Agent suit le routage, comme le chemin direct.

L'incident (relevé le 2026-10-01 à la demande de l'opérateur, « le routage
fonctionne-t-il comme avant ? ») : par le harnais, le modèle était toujours
celui du rôle `standard`, quel que soit le type de tâche détecté. Le type
n'était que *dit* dans les en-têtes. Et ces tours — le cas par défaut —
n'écrivaient rien au journal d'audit : ils manquaient aux latences mesurées.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.conversation import chemin_du_tour, contexte_du_tour, routes, tour_par_l_agent
from backend.core.router import RoutingDecision


def _decision(model="code-27b", role="code", num_ctx=65536):
    return RoutingDecision(task_type="code_generation", role=role, model=model,
                           tier="quality", reason="default priority; no VRAM constraint",
                           num_ctx=num_ctx)


class _Agent:
    def __init__(self):
        self.appels = []

    async def routing_decision(self, task_type=None, *, forced_role=None, required_ctx=0, **_):
        self.appels.append({"task_type": task_type, "forced_role": forced_role,
                            "required_ctx": required_ctx})
        return _decision()

    async def modeles_charges(self):
        return []


@pytest.fixture
def agent(monkeypatch):
    a = _Agent()
    import backend.core.agent_registry as reg

    monkeypatch.setattr(reg, "get_agent_registry", lambda: SimpleNamespace(get=lambda nom: a))
    monkeypatch.delenv("HERMES_MISSION_MODEL", raising=False)
    return a


def test_le_harnais_demande_au_routeur_le_type_de_tache_detecte(agent):
    resolution = SimpleNamespace(task_type="code_generation")
    decision, _ = asyncio.run(routes._decision_du_harnais(
        "hermes_prime", resolution, None, [{"role": "user", "content": "écris un script"}]))
    assert decision.model == "code-27b"
    assert agent.appels[0]["task_type"] == "code_generation"


def test_le_harnais_exige_au_moins_64k(agent):
    """En dessous, les schémas d'outils de l'agent sont tronqués et il
    répond qu'il n'a pas d'outils (CLAUDE.md, `context_guard.py`)."""
    asyncio.run(routes._decision_du_harnais(
        "hermes_prime", SimpleNamespace(task_type="conversation"), None,
        [{"role": "user", "content": "salut"}]))
    assert agent.appels[0]["required_ctx"] >= chemin_du_tour.FENETRE_MIN_HARNAIS == 65536


def test_le_surcout_de_l_agent_compte_dans_la_fenetre_exigee(agent):
    """Une longue conversation : le prompt de l'agent ajoute ~10 k jetons
    au texte, que la fenêtre retenue doit aussi tenir."""
    long = [{"role": "user", "content": "x" * 300_000}]
    asyncio.run(routes._decision_du_harnais(
        "hermes_prime", SimpleNamespace(task_type="conversation"), None, long))
    from backend.core.router import contexte_requis

    assert agent.appels[0]["required_ctx"] == contexte_requis(long) + chemin_du_tour.SURCOUT_HARNAIS


def test_un_choix_manuel_reste_un_choix_manuel(agent):
    asyncio.run(routes._decision_du_harnais(
        "hermes_prime", SimpleNamespace(task_type="conversation"), "reasoning", []))
    assert agent.appels[0]["forced_role"] == "reasoning"


def test_le_modele_impose_par_l_operateur_gagne_et_le_dit(agent, monkeypatch):
    monkeypatch.setenv("HERMES_MISSION_MODEL", "gpt-oss-20b-128k")
    decision, _ = asyncio.run(routes._decision_du_harnais(
        "hermes_prime", SimpleNamespace(task_type="conversation"), None, []))
    assert decision.model == "gpt-oss-20b-128k"
    assert "HERMES_MISSION_MODEL" in decision.reason


@pytest.mark.parametrize("vitesses, attendu", [
    ({"redacteur": 156, "vif": 1370}, "vif"),       # 2026-12-27 : deux minutes et demie de silence pour une recherche web
    ({"redacteur": 900, "vif": 1370}, "redacteur"),  # assez rapide : le choix du routeur tient
    ({"vif": 1370}, "redacteur"),                    # vitesse inconnue : on ne devine pas
    ({"redacteur": 156, "vif": 120}, "redacteur"),   # le remplaçant serait plus lent encore
])
def test_en_automatique_un_modele_trop_lent_a_lire_laisse_sa_place(agent, monkeypatch, vitesses, attendu):
    from backend.core import config

    monkeypatch.setattr(config, "load_models_config", lambda: {"llamacpp": {m: {"vitesse": {"lecture": v}} for m, v in vitesses.items()}})

    async def decider(task_type=None, *, forced_role=None, required_ctx=0, **_):
        return _decision("vif", "standard", 262144) if forced_role == "standard" else _decision("redacteur", "standard_qualite", 262144)

    agent.routing_decision = decider
    decision, _ = asyncio.run(routes._decision_du_harnais("hermes_prime", SimpleNamespace(task_type="code_generation"), None, []))
    assert decision.model == attendu and decision.task_type == "code_generation"
    choisi, _ = asyncio.run(routes._decision_du_harnais("hermes_prime", SimpleNamespace(task_type="recherche"), "standard_qualite", []))
    assert choisi.model == "redacteur"  # choisi à la main : jamais remplacé


def test_le_tour_sert_le_modele_route_et_s_inscrit_au_journal(monkeypatch, tmp_path):
    from backend.conversation.conversation_manager import ConversationManager
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.core import audit_log
    from backend.memory.db import init_db, make_engine, make_session_factory
    from backend.ral.adapters.hermes_agent_acp import Tour
    import backend.ral.adapters.sessions_de_mission as sess

    servis, modeles_du_tour, journal = [], [], []

    class _Registre:
        async def tour(self, cle, workspace, texte, *, amorce="", modele="", delai=0,
                       au_fil_de_l_eau=None):
            modeles_du_tour.append(modele)
            au_fil_de_l_eau("reponse", "voila")
            return Tour(texte="voila", stop="end_turn")

    async def _servir(bail, modele, fenetre=0):
        servis.append((modele, fenetre))

    monkeypatch.setattr(sess, "registre", lambda: _Registre())
    monkeypatch.setattr(tour_par_l_agent, "_servir_sous_bail", _servir)
    monkeypatch.setattr(audit_log, "record", lambda s, entree: journal.append(entree))

    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    mgr = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
    session_id, model_messages, intent = mgr.begin_stream("", "écris un script")

    async def scenario():
        reponse = await tour_par_l_agent._repondre_par_le_harnais(
            mgr, session_id, "écris un script", intent, model_messages,
            project_id="p-1", project_root=str(tmp_path),
            resolution=SimpleNamespace(task_type="code_generation", source="regles",
                                       explanation="mot-clé"),
            decision=_decision(), id_explication="d-1")
        lignes = [json.loads(l) async for l in reponse.body_iterator]
        return reponse.headers, lignes

    entetes, lignes = asyncio.run(scenario())
    assert modeles_du_tour == ["code-27b"] and servis == [("code-27b", 65536)]
    assert entetes["x-hermes-model"] == "code-27b" and entetes["x-hermes-role"] == "code"
    assert entetes["x-hermes-decision-id"] == "d-1"
    assert next(l for l in lignes if l["kind"] == "done")["context"]["window"] == 65536
    assert len(journal) == 1
    assert journal[0].routing_decision["model_selected"] == "code-27b"
    assert journal[0].routing_decision["runtime"] == "hermes-agent-acp"
    assert journal[0].result == "success" and journal[0].first_token_ms is not None


def test_sans_projet_chaque_conversation_a_sa_session_d_agent():
    """Avant le 2026-10-01, sans projet lié, pas de harnais du tout : le
    défaut choisi par l'opérateur ne valait que dans un cas sur deux."""
    from backend.conversation import harnais

    assert harnais.cle_de("", "c-1") == "conversation:c-1"
    assert harnais.cle_de("", "c-1") != harnais.cle_de("", "c-2")
    # Avec un projet lié aussi, depuis le 2026-10-01 (troisième passe) :
    # `test_deux_conversations_du_meme_projet_ne_partagent_pas_leur_session`.
    assert harnais.cle_de("p-1", "c-1") == "conversation:c-1"


def test_deux_conversations_du_meme_projet_ne_partagent_pas_leur_session():
    """Décision de l'opérateur (2026-10-01) : la session `projet:` partagée
    mêlait les historiques de deux conversations et faisait attendre un tour
    de chat derrière la mission en cours. Les missions, elles, la gardent."""
    from backend.conversation import harnais
    from backend.ral.adapters.sessions_de_mission import cle_de_session

    assert harnais.cle_de("p-1", "c-1") == "conversation:c-1"
    assert harnais.cle_de("p-1", "c-1") != harnais.cle_de("p-1", "c-2")
    assert harnais.cle_de("p-1") == "projet:p-1"
    assert cle_de_session({"project_id": "p-1", "mission_id": "m"}) == "projet:p-1"


def test_l_espace_sans_projet_est_sous_l_etat_de_hermes_os(monkeypatch, tmp_path):
    """Jamais le dépôt, jamais `~` : l'agent y écrit avec ses outils."""
    from pathlib import Path

    from backend.conversation import harnais
    from backend.core import etat

    monkeypatch.setattr(etat, "racine", lambda: tmp_path)
    espace = Path(harnais.espace_sans_projet())
    assert espace.is_dir() and espace.is_relative_to(tmp_path)


def test_l_amorce_donne_a_l_agent_le_chemin_d_ecriture_autorise(monkeypatch):
    """Mesuré le 2026-10-01 : trois minutes de détours (`write_file` refusé
    par Aegis, essai hors projet, recherche d'un terminal absent) avant que
    l'agent trouve `files_apply` et son `project_id`."""
    from backend.skills import registre as competences

    monkeypatch.setattr(competences, "rappel_pour_brief", lambda: "rappel")
    avec = contexte_du_tour._amorce_du_chat("p-42")
    assert "files_apply" in avec and "p-42" in avec
    sans = contexte_du_tour._amorce_du_chat("")
    assert "aucun projet" in sans and "files_apply" not in sans


@pytest.fixture
def conversation(tmp_path):
    from backend.conversation.conversation_manager import ConversationManager
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    return ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))


def _tour(mgr, sid, question, reponse, meta):
    sid, _, _ = mgr.begin_stream(sid, question)
    mgr.finish_stream(sid, reponse, metadata=meta)
    return sid


def test_un_tour_direct_est_rendu_a_l_agent_au_retour(conversation):
    """Mesuré au navigateur le 2026-10-01 : « Vite » (agent), « Lourd »
    (direct), retour à l'agent — « je n'ai pas de contexte de cette
    conversation au-delà de ma réponse immédiate »."""
    mgr = conversation
    sid = _tour(mgr, "", "synonyme de rapide ?", "Vite.",
                {"runtime": "hermes-agent-acp", "agent_session": "s-1"})
    sid = _tour(mgr, sid, "antonyme de rapide ?", "Lourd.", {"runtime": "direct"})
    mgr.begin_stream(sid, "rappelle les deux mots")
    texte = contexte_du_tour._rattrapage_pour_l_agent(mgr, sid, "s-1")
    assert "Lourd." in texte and "antonyme" in texte
    assert "Vite." not in texte, "l'agent a déjà vu son propre tour"
    assert "rappelle les deux mots" not in texte, "le message courant part à part"


def test_une_session_d_agent_neuve_recoit_tout_l_historique(conversation):
    """Après un redémarrage du backend, l'identifiant ne survit pas : la
    session d'agent est neuve dans une conversation qui ne l'est pas."""
    mgr = conversation
    sid = _tour(mgr, "", "je m'appelle Léo", "Enchanté Léo.",
                {"runtime": "hermes-agent-acp", "agent_session": "s-ancienne"})
    mgr.begin_stream(sid, "comment je m'appelle ?")
    texte = contexte_du_tour._rattrapage_pour_l_agent(mgr, sid, "s-neuve")
    assert "je m'appelle Léo" in texte and "Enchanté Léo." in texte


def test_rien_a_rattraper_quand_l_agent_a_tout_vu(conversation):
    mgr = conversation
    sid = _tour(mgr, "", "bonjour", "Salut.",
                {"runtime": "hermes-agent-acp", "agent_session": "s-1"})
    mgr.begin_stream(sid, "ça va ?")
    assert contexte_du_tour._rattrapage_pour_l_agent(mgr, sid, "s-1") == ""


def test_l_accuse_d_annulation_et_le_message_renvoye_ne_sont_pas_rattrapes(conversation):
    """Conversation du 1er novembre : « Action annulée » rendu à chaque reprise, et
    « 1c… » à la fois dans le rattrapage et dans le tour."""
    mgr = conversation
    sid = _tour(mgr, "", "fais le site", "D'accord.",
                {"runtime": "hermes-agent-acp", "agent_session": "s-1"})
    mgr.begin_stream(sid, "reprend")
    mgr.cancel_action(sid)
    mgr.begin_stream(sid, "reprend")
    assert contexte_du_tour._rattrapage_pour_l_agent(mgr, sid, "s-1") == ""


def test_une_relance_ne_declenche_pas_de_recherche_de_connaissances(monkeypatch):
    """« reprend » ramenait des tableaux de bancs sans rapport avec le site."""
    def interdit(*a, **k):
        raise AssertionError("aucune recherche attendue")
    monkeypatch.setattr("backend.knowledge.compilateur.compiler", interdit)
    texte, rapport = contexte_du_tour._connaissances_du_tour("reprend", None, "local")
    assert texte == "" and rapport["elements"] == []


def test_le_rattrapage_est_borne(conversation):
    mgr = conversation
    sid = ""
    for i in range(30):
        sid = _tour(mgr, sid, f"question {i} " + "x" * 2000, f"réponse {i}", {"runtime": "direct"})
    mgr.begin_stream(sid, "suite")
    texte = contexte_du_tour._rattrapage_pour_l_agent(mgr, sid, "")
    assert len(texte) < contexte_du_tour.RATTRAPAGE_MAX_CARACTERES + 3000
    assert "réponse 29" in texte and "omis" in texte


def test_le_reglage_de_raisonnement_choisi_atteint_le_relais_pendant_le_tour(
        monkeypatch, tmp_path):
    """2026-10-01 : par Hermes Agent, le Model Picker affichait des réglages
    de raisonnement que rien n'appliquait. La décision les porte désormais,
    et le relais les tient le temps du tour — pas au-delà."""
    import dataclasses

    from backend.conversation.conversation_manager import ConversationManager
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.memory.db import init_db, make_engine, make_session_factory
    from backend.ral.adapters.hermes_agent_acp import Tour
    from backend.runtime import relais_agent
    import backend.ral.adapters.sessions_de_mission as sess

    relais_agent.reset_pour_tests()
    vus = []

    class _Registre:
        async def tour(self, cle, workspace, texte, **_):
            session = relais_agent._par_cle[cle]
            vus.append((cle, session.bail is not None, session.reglage))
            return Tour(texte="ok", stop="end_turn")

    async def _servir(bail, modele, fenetre=0):
        pass

    monkeypatch.setattr(sess, "registre", lambda: _Registre())
    monkeypatch.setattr(tour_par_l_agent, "_servir_sous_bail", _servir)
    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    mgr = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
    session_id, model_messages, intent = mgr.begin_stream("", "réfléchis")
    decision = dataclasses.replace(_decision(), thinking=True, reasoning_effort="high")

    async def scenario():
        reponse = await tour_par_l_agent._repondre_par_le_harnais(
            mgr, session_id, "réfléchis", intent, model_messages,
            project_id="p-1", project_root=str(tmp_path), decision=decision)
        [l async for l in reponse.body_iterator]
        return reponse.headers

    entetes = asyncio.run(scenario())
    cle = f"conversation:{session_id}"
    assert vus == [(cle, True, {"think": True, "reasoning_effort": "high",
                                "reasoning_budget_tokens": None})]
    assert relais_agent._par_cle[cle].reglage is None, "réglage resté posé après le tour"
    assert entetes["x-hermes-thinking"] == "true"
    assert entetes["x-hermes-reasoning-ignored"] == ""
    relais_agent.reset_pour_tests()


# ═══ Un modèle qui ne tient pas la fenêtre de l'agent part en direct ═══

@pytest.fixture
def catalogue(monkeypatch):
    from backend.runtime import llamacpp_catalog

    monkeypatch.setattr(llamacpp_catalog, "_catalog", lambda: {
        "ocr-8k": {"gguf": "x.gguf", "context": 8192},
        "petit-role-grand-plafond": {"gguf": "x.gguf", "context": 32768,
                                     "context_max": 128000},
        "agent-128k": {"gguf": "x.gguf", "context": 131072},
    })


def test_un_modele_specialise_part_en_direct_par_hermes_prime(catalogue):
    """Smoke test 2026-10-07 : l'OCR (8 192) choisi dans l'Assistant partait
    au harnais, et Hermes Agent refusait le tour. Il n'appelle aucun outil :
    il se sert en direct, et la raison le dit."""
    decision, hors = routes._harnais_ou_direct(
        _decision(model="ocr-8k", role="ocr", num_ctx=8192),
        [{"role": "user", "content": "transcris"}])
    assert hors.startswith("MODEL_CONTEXT_INSUFFICIENT")
    assert "Hermes Prime" in hors and "8192" in hors
    assert decision.num_ctx == 8192, "le chemin direct garde la fenêtre du rôle"


def test_un_role_a_petite_fenetre_mais_grand_plafond_reste_au_harnais(catalogue):
    """`resume_fond` : 32 768 pour le rôle, 128 000 au catalogue. Pas de faux
    rejet — le harnais le sert au plafond du tag."""
    decision, hors = routes._harnais_ou_direct(
        _decision(model="petit-role-grand-plafond", role="resume_fond", num_ctx=32768),
        [{"role": "user", "content": "résume"}])
    assert hors == ""
    assert decision.num_ctx == 128000, "le harnais sert le plafond du tag (2026-10-22)"


def test_un_modele_d_agent_est_inchange(catalogue):
    decision, hors = routes._harnais_ou_direct(
        _decision(model="agent-128k", num_ctx=131072), [{"role": "user", "content": "x"}])
    assert hors == "" and decision.num_ctx == 131072


def test_une_capacite_inconnue_garde_le_harnais(catalogue):
    """Un tag Ollama n'a pas d'entrée llama.cpp : pas de refus sur une
    donnée absente."""
    decision, hors = routes._harnais_ou_direct(
        _decision(model="qwen3.5:9b-128k", num_ctx=65536), [{"role": "user", "content": "x"}])
    assert hors == "" and decision.num_ctx == 65536


def test_le_plancher_du_harnais_est_celui_du_verdict_agentique():
    from backend.model_intelligence.model_intelligence_models import ModelProfile

    assert chemin_du_tour.FENETRE_MIN_HARNAIS == ModelProfile.AGENTIC_MIN_CONTEXT


def test_la_raison_composee_reste_lisible_en_entier():
    raison = chemin_du_tour._raison_fr("fits available VRAM (12.0 GB) | MODEL_CONTEXT_INSUFFICIENT — x")
    assert raison.startswith("tient dans la VRAM disponible (12.0 Gio)")
    assert raison.endswith("MODEL_CONTEXT_INSUFFICIENT — x")


# ═══ Un modèle qui ne converse pas n'est pas servi au chat ═══

@pytest.fixture
def roles(monkeypatch):
    import backend.core.config as config

    monkeypatch.setattr(config, "load_models_config", lambda: {"roles": {
        "ocr": {"model": "ocr-1b"}, "reranker": {"model": "rerank-0.6b"},
        "standard": {"model": "polyvalent"}, "vision": {"model": "polyvalent-vl"},
        "embedding": {"model": "vecteurs"}, "perception": {"model": "voyant"}, "resume_fond": {"model": "petit"},
    }})


@pytest.mark.parametrize("choix", ["ocr", "ocr-1b", "rerank-0.6b", "embedding", "voyant"])
def test_un_modele_specialise_est_reconnu(roles, choix):
    """Smoke test 2026-10-07 : `lightonocr-2-1b` choisi dans l'Assistant
    « répondait » en transcrivant le prompt système."""
    assert chemin_du_tour._specialite_seule(choix)


@pytest.mark.parametrize("choix", ["standard", "polyvalent", "polyvalent-vl", "petit",
                                   "tag-hors-catalogue"])
def test_un_modele_qui_converse_n_est_pas_ecarte(roles, choix):
    assert chemin_du_tour._specialite_seule(choix) == ""


def test_le_tour_d_un_modele_specialise_est_route_automatiquement(monkeypatch, roles, tmp_path):
    """Bout en bout du handler : le routage reçoit `forced_role=None`, et
    l'en-tête dit pourquoi — rien ne bloque."""
    import asyncio

    from backend.conversation import harnais as _harnais
    from backend.conversation.conversation_manager import ConversationManager
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.core import audit_log
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    monkeypatch.setattr(routes, "_manager", ConversationManager(
        store=SqliteConversationStore(make_session_factory(engine))))
    monkeypatch.setattr(audit_log, "record", lambda *a, **k: None)

    vus = {}

    class _Agent:
        async def modeles_charges(self):
            return []

        async def respond_events(self, messages, *, forced_role=None, **_):
            vus["forced_role"] = forced_role

            async def _flux():
                if False:
                    yield None
            return _decision(model="polyvalent", role="standard"), _flux()

    import backend.core.agent_registry as reg

    monkeypatch.setattr(reg, "get_agent_registry", lambda: SimpleNamespace(get=lambda _n: _Agent()))
    monkeypatch.setattr(_harnais, "disponible", lambda _e: (False, "test : pas de harnais"))
    monkeypatch.setattr(routes, "_expliquer_le_routage", lambda *a, **k: "")
    reponse = asyncio.run(routes.stream_message({"message": "bonjour", "role": "ocr",
                                                 "task_type": "conversation"}))
    assert vus["forced_role"] is None
    from urllib.parse import unquote

    assert "ocr est un modèle spécialisé" in unquote(reponse.headers["X-Hermes-Reason"])


def test_le_plan_se_lit_dans_les_arguments_de_todo_list():
    """L'adaptateur ACP teste le nom `todo`, et le résultat est un rendu en texte."""
    def appel(todos, merge=False):
        return [{"name": "todo_list: planning", "arguments": {"todos": todos, "merge": merge}, "result": "todo_list result"}]

    plan = contexte_du_tour._plan_du_resultat("tool_result", appel([
        {"id": "1", "content": "a", "status": "pending"}, {"id": "2", "content": "b", "status": "pending"}]))
    assert [e["statut"] for e in plan["etapes"]] == ["pending", "pending"]
    suite = contexte_du_tour._plan_du_resultat("tool_result", appel([{"id": "1", "content": "a", "status": "completed"}], True), plan)
    assert [e["statut"] for e in suite["etapes"]] == ["completed", "pending"], "merge garde le reste"
    assert contexte_du_tour._plan_du_resultat("tool_result", appel([])) == {}
    assert contexte_du_tour._plan_du_resultat("content", None) == {}


def test_un_plan_inacheve_survit_a_une_session_d_agent_qui_repart():
    """Backend relancé ou compression : l'amorce rend à l'agent ce qu'il lui reste à faire."""
    def gestionnaire(plan):
        message = SimpleNamespace(metadata={"plan": plan})
        return SimpleNamespace(get_session=lambda _id: SimpleNamespace(messages=[SimpleNamespace(metadata=None), message]))

    inacheve = {"etapes": [{"texte": "créer", "statut": "completed"}, {"texte": "tester", "statut": "pending"}]}
    amorce = contexte_du_tour._plan_a_reprendre(gestionnaire(inacheve), "c1")
    assert "- [pending] tester" in amorce and "- [completed] créer" in amorce

    fini = {"etapes": [{"texte": "créer", "statut": "completed"}]}
    assert contexte_du_tour._plan_a_reprendre(gestionnaire(fini), "c1") == ""


def test_verifier_prend_le_script_du_projet_jamais_une_commande_inventee(tmp_path):
    assert routes._runner_du_projet(str(tmp_path)) == ""
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest"}}', encoding="utf-8")
    assert routes._runner_du_projet(str(tmp_path)) == "npm_test"
    (tmp_path / "package.json").write_text('{"scripts": {"build": "x", "test": "y"}}', encoding="utf-8")
    assert routes._runner_du_projet(str(tmp_path)) == "npm_build"
    (tmp_path / "package.json").write_text("pas du json", encoding="utf-8")
    assert routes._runner_du_projet(str(tmp_path)) == ""


def test_le_mode_plan_a_sa_session_et_ne_peut_rien_ecrire():
    from backend.conversation import harnais
    from backend.ral.adapters.sessions_de_mission import _outils_refuses

    assert "write_file" in _outils_refuses(harnais.cle_de("p", "c") + harnais.SUFFIXE_PLAN)
    assert "mcp__hermes_ollama__files_apply" in _outils_refuses(harnais.cle_de("p", "c") + harnais.SUFFIXE_PLAN)
    assert _outils_refuses(harnais.cle_de("p", "c")) == ()
