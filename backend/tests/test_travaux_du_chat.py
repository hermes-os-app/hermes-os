"""Ce que le chat fait sans qu'on le regarde (`backend/conversation/travaux.py` et ses voisins, 2026-12-24)."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.conversation import corrections, document_vivant, routes_travaux, travaux
from backend.conversation.conversation_manager import ConversationManager
from backend.conversation.conversation_models import Message, MessageRole
from backend.runtime import sous_agents


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    from backend.core import etat

    def chemin(*parties):
        p = tmp_path.joinpath("etat", *parties)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    monkeypatch.setattr(etat, "chemin", chemin)
    m = ConversationManager()
    monkeypatch.setattr(m, "_store_or_none", lambda: None)
    monkeypatch.setattr(travaux, "_manager", lambda: m)
    monkeypatch.setattr(travaux, "_carte_libre", lambda: True)
    monkeypatch.setattr(travaux, "_tour", None)
    avis = []
    monkeypatch.setattr(travaux, "_prevenir", lambda t, statut: avis.append((t["id"], statut)))
    m.avis = avis
    return m


@pytest.fixture
def fil(mgr):
    s = mgr.create_session("op")
    s.messages += [Message(MessageRole.USER, "Range mes notes"), Message(MessageRole.HERMES, "C'est rangé.", metadata={
        "livraison": {"crees": ["notes.md"], "modifies": []}})]
    return s


# ── Ouvrir ───────────────────────────────────────────────────────────────


def test_un_travail_de_fond_a_son_propre_fil_et_connait_le_dernier_echange(mgr, fil):
    t = travaux.ouvrir("fond", fil.session_id, "Compte les notes")
    assert t["fille"] != fil.session_id
    message = travaux._message(t)
    assert "C'est rangé." in message and message.endswith("Compte les notes")


def test_un_travail_de_fond_n_en_ouvre_pas_un_autre(mgr, fil):
    """Un agent qui se relance lui-même remplirait la nuit : la chaîne s'arrête au premier maillon."""
    t = travaux.ouvrir("fond", fil.session_id, "Compte")
    with pytest.raises(ValueError, match="déjà un travail de fond"):
        travaux.ouvrir("fond", t["fille"], "Recommence")


def test_le_nombre_de_travaux_ouverts_est_borne(mgr, fil):
    for i in range(travaux.ACTIFS_MAX):
        travaux.ouvrir("fond", fil.session_id, f"n° {i}")
    with pytest.raises(ValueError, match="arrêtes-en un"):
        travaux.ouvrir("fond", fil.session_id, "un de trop")


@pytest.mark.parametrize("champs", [{"minutes": 1}, {"minutes": None}, {"heure": "25:00"}, {"heure": "midi"}])
def test_une_repetition_sans_cadence_raisonnable_est_refusee(mgr, fil, champs):
    with pytest.raises(ValueError):
        travaux.ouvrir("repete", fil.session_id, "Regarde", **champs)


def test_l_heure_passee_repart_demain():
    midi = datetime(2026, 12, 24, 12, 0)
    assert datetime.fromtimestamp(travaux.prochaine_heure("08:30", midi)) == datetime(2026, 12, 25, 8, 30)
    assert datetime.fromtimestamp(travaux.prochaine_heure("18h05", midi)) == datetime(2026, 12, 24, 18, 5)


def test_la_relecture_porte_la_demande_la_reponse_et_les_fichiers(mgr, fil):
    texte = travaux.ouvrir("relecture", fil.session_id)["texte"]
    assert all(x in texte for x in ("Range mes notes", "C'est rangé.", "notes.md", "Ne modifie rien"))


# ── L'objectif ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("texte, attendu", [
    ("OBJECTIF ATTEINT : 12 tests verts", "atteint"), ("objectif en cours : reste la page", "en_cours"),
    ("OBJECTIF BLOQUÉ il me faut le mot de passe", "bloque"), ("J'ai fini !", "en_cours"),
    ("Je dirai OBJECTIF ATTEINT plus tard.\nOBJECTIF EN COURS", "en_cours")])
def test_le_verdict_est_le_dernier_ecrit(texte, attendu):
    assert travaux.verdict(texte) == attendu


def test_un_objectif_dit_atteint_est_verifie_une_fois_avant_d_etre_clos(mgr, fil):
    """« success: True, 5/5 » sur un dossier vide : une réussite annoncée se revérifie."""
    t = travaux.ouvrir("objectif", fil.session_id, "tous les tests passent")
    travaux._apres_le_tour(t["id"], "termine", "OBJECTIF ATTEINT")
    t = travaux.trouver(t["id"])
    assert t["statut"] == "en_attente" and "sans croire ta réponse" in travaux._message(t)
    travaux._apres_le_tour(t["id"], "termine", "OBJECTIF ATTEINT, relancé")
    assert travaux.trouver(t["id"])["statut"] == "fini"


def test_un_objectif_s_arrete_au_nombre_de_tours_et_le_dit(mgr, fil):
    t = travaux.ouvrir("objectif", fil.session_id, "impossible", essais_max=2)
    for _ in range(2):
        travaux._apres_le_tour(t["id"], "termine", "OBJECTIF EN COURS")
    fini = travaux.trouver(t["id"])
    assert fini["statut"] == "echec" and "pas atteint en 2 tours" in fini["raison"]


def test_une_reponse_arretee_par_l_operateur_n_est_pas_relancee(mgr, fil):
    t = travaux.ouvrir("objectif", fil.session_id, "x")
    travaux._apres_le_tour(t["id"], "annule", "")
    assert travaux.trouver(t["id"])["statut"] == "arrete" and mgr.avis == []


def test_une_repetition_en_echec_repasse_quand_meme(mgr, fil):
    t = travaux.ouvrir("repete", fil.session_id, "Regarde", minutes=30)
    travaux._apres_le_tour(t["id"], "erreur", "", "modèle non servi")
    t = travaux.trouver(t["id"])
    assert t["statut"] == "planifie" and t["prochain"] > time.time() + 1700 and t["raison"] == "modèle non servi"
    assert mgr.avis == [(t["id"], "echec")]


# ── Le moteur ────────────────────────────────────────────────────────────


def _passer_avec(monkeypatch, *, libre: bool):
    joues = []

    async def jouer(t):
        joues.append(t["id"])

    monkeypatch.setattr(travaux, "_jouer", jouer)
    monkeypatch.setattr(travaux, "_place_pour_un_tour", lambda: libre)

    async def passages():
        await travaux.passer()
        await travaux.passer()
        if travaux._tour:
            await travaux._tour

    asyncio.run(passages())
    return joues


def test_un_seul_tour_a_la_fois_et_le_plus_ancien_d_abord(mgr, fil, monkeypatch):
    premier = travaux.ouvrir("fond", fil.session_id, "un")
    travaux.modifier(premier["id"], cree=time.time() - 60)
    travaux.ouvrir("fond", fil.session_id, "deux")
    assert _passer_avec(monkeypatch, libre=True) == [premier["id"]]


def test_rien_ne_part_quand_la_carte_est_prise(mgr, fil, monkeypatch):
    t = travaux.ouvrir("fond", fil.session_id, "un")
    assert _passer_avec(monkeypatch, libre=False) == []
    assert travaux.trouver(t["id"])["statut"] == "en_attente"


def test_un_tour_coupe_par_un_redemarrage_est_dit_pas_rejoue(mgr, fil, monkeypatch):
    t = travaux.ouvrir("fond", fil.session_id, "un")
    travaux.modifier(t["id"], statut="en_cours")

    async def demarrer():
        monkeypatch.setattr(travaux, "_horloge", None)
        travaux.demarrer()
        travaux.arreter_l_horloge()

    asyncio.run(demarrer())
    assert "redémarrage" in travaux.trouver(t["id"])["raison"]


# ── Surveiller ───────────────────────────────────────────────────────────


def test_un_fichier_qui_change_previent_et_lance_la_suite(mgr, fil, tmp_path):
    f = tmp_path / "rapport.txt"
    f.write_text("a")
    t = travaux.ouvrir("surveille", fil.session_id, quoi="fichier", cible=str(f), puis="Résume-le")

    async def vivre():
        await travaux._surveiller(travaux.trouver(t["id"]), time.time())
        assert travaux.trouver(t["id"])["statut"] == "planifie", "le premier relevé ne fait que noter l'état"
        f.write_text("beaucoup plus long")
        await travaux._surveiller(travaux.trouver(t["id"]), time.time())

    asyncio.run(vivre())
    assert travaux.trouver(t["id"])["statut"] == "fini" and (t["id"], "fini") in mgr.avis
    assert any(x["genre"] == "fond" and x["texte"].startswith("Résume-le") for x in travaux.lister())


def test_la_carte_libre_se_confirme_deux_fois(mgr, fil):
    """Entre deux bancs, elle n'est libre que quelques secondes : une fausse alerte le 2026-12-24."""
    t = travaux.ouvrir("surveille", fil.session_id, quoi="carte")
    assert asyncio.run(travaux._regarder({**t, "etat": 0}))[0] is False
    assert asyncio.run(travaux._regarder({**t, "etat": 1}))[0] is True


def test_une_surveillance_qui_echoue_finit_par_le_dire(mgr, fil, monkeypatch):
    async def casse(t):
        raise RuntimeError("page introuvable")

    monkeypatch.setattr(travaux, "_regarder", casse)
    t = travaux.ouvrir("surveille", fil.session_id, quoi="page", cible="https://exemple.fr")
    for _ in range(5):
        asyncio.run(travaux._surveiller(travaux.trouver(t["id"]), time.time()))
    assert travaux.trouver(t["id"])["statut"] == "echec"


# ── Corrections, document, détachement ───────────────────────────────────


def test_une_correction_vaut_partout_ou_dans_son_projet(mgr):
    corrections.retenir("Réponds court")
    c = corrections.retenir("Tests en français", projet_id="p1")
    assert "Tests en français" in corrections.pour_l_agent("p1") and "Tests" not in corrections.pour_l_agent("p2")
    assert corrections.retenir("réponds court")["texte"] == "Réponds court", "pas de doublon"
    assert corrections.oublier(c["id"]) and not corrections.oublier(c["id"])


def test_le_document_refuse_une_version_perimee(mgr):
    v1 = document_vivant.ecrire("conv_1", "bonjour", "")
    document_vivant.ecrire("conv_1", "bonjour à deux", v1["version"])
    with pytest.raises(document_vivant.VersionPerimee):
        document_vivant.ecrire("conv_1", "j'écrase", v1["version"])
    with pytest.raises(ValueError):
        document_vivant.lire("../secrets")


@pytest.fixture
def client(mgr):
    app = FastAPI()
    app.include_router(routes_travaux.router)
    return TestClient(app)


def test_detacher_n_emporte_que_l_echange(client, mgr, fil):
    fil.messages += [Message(MessageRole.USER, "Autre sujet"), Message(MessageRole.HERMES, "Oui ?")]
    r = client.post("/assistant/detacher", json={"session_id": fil.session_id, "jusqua": 4}).json()
    assert [m.content for m in mgr.get_session(r["session_id"]).messages] == ["Autre sujet", "Oui ?"]
    assert len(fil.messages) == 4


def test_les_refus_sont_des_phrases(client, fil):
    r = client.post("/assistant/travaux", json={"genre": "surveille", "session_id": fil.session_id, "quoi": "page"})
    assert r.status_code == 422 and "adresse" in r.json()["detail"]
    assert client.post("/assistant/travaux", json={"genre": "fond", "session_id": "inconnue", "texte": "x"}).status_code == 404


def _petit_modele(monkeypatch, morceaux):
    """Le serveur est simulé, pas la fonction : simulée, elle acceptait un appel que le vrai refusait (503 à chaque aparté, 2026-12-25)."""
    from backend.conversation import resume_fond

    demandes = []

    def serveur(requete):
        demandes.append(json.loads(requete.content))
        corps = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': m}}]})}\n\n" for m in morceaux) + "data: [DONE]\n\n"
        return httpx.Response(200, text=corps, headers={"content-type": "text/event-stream"})

    vrai = httpx.AsyncClient
    monkeypatch.setattr(resume_fond.httpx, "AsyncClient", lambda **k: vrai(**k, transport=httpx.MockTransport(serveur)))
    return demandes


def _lu(reponse):
    lignes = [json.loads(x) for x in reponse.text.splitlines()]
    return "".join(x.get("texte", "") for x in lignes), lignes[-1]


def test_un_aparte_n_entre_pas_dans_la_conversation(client, fil, monkeypatch):
    demandes = _petit_modele(monkeypatch, ["notes", ".md"])
    r = client.post("/assistant/aparte", json={"session_id": fil.session_id, "question": "Et là ?", "echanges": [
        {"role": "user", "content": "Quel fichier ?"}, {"role": "assistant", "content": "Lequel ?"}]})
    assert _lu(r) == ("notes.md", {"fini": True}) and len(fil.messages) == 2
    vus = demandes[0]["messages"]
    assert "C'est rangé." in vus[0]["content"] and [m["content"] for m in vus[1:]] == ["Quel fichier ?", "Lequel ?", "Et là ?"]


def test_un_aparte_s_ouvre_sans_conversation(client, fil, monkeypatch):
    demandes = _petit_modele(monkeypatch, ["Canberra."])
    assert _lu(client.post("/assistant/aparte", json={"question": "La capitale de l'Australie ?"}))[0] == "Canberra."
    assert "Conversation principale" not in demandes[0]["messages"][0]["content"]
    assert client.post("/assistant/aparte", json={"question": " "}).status_code == 422


@pytest.mark.parametrize("morceaux, attendu", [
    (["Canberra.", "</think>", "Canberra."], "Canberra."),
    (["Canberra.", "</thi", "nk>Canberra."], "Canberra."),
    (["</think>", "Canberra."], "Canberra."),
    (["2 <", " 3"], "2 < 3"),
])
def test_le_petit_modele_ne_repond_pas_deux_fois(client, fil, monkeypatch, morceaux, attendu):
    """Vu le 2026-12-27 : la réponse, `</think>`, puis la même réponse."""
    from backend.conversation.resume_fond import sans_doublon

    _petit_modele(monkeypatch, morceaux)
    assert _lu(client.post("/assistant/aparte", json={"question": "?"}))[0] == attendu
    assert sans_doublon("".join(morceaux)) == attendu


def test_un_petit_modele_muet_se_dit(client, fil, monkeypatch):
    _petit_modele(monkeypatch, [])
    assert "rien répondu" in _lu(client.post("/assistant/aparte", json={"question": "?"}))[1]["erreur"]


# ── Le message final et les sous-agents ──────────────────────────────────


def test_le_debut_de_la_reponse_finale_se_compte_comme_l_ecran():
    from backend.conversation.trace_du_tour import _TraceDuTour

    t = _TraceDuTour()
    t.noter("content", None, "Je cherche 🔎.")
    t.noter("tool_calls", [{"function": {"name": "read_file"}}])
    t.noter("content", None, "Voilà.")
    assert t.metadata()["debut_final"] == 14, "un emoji vaut deux unités en JavaScript"
    sans_suite = _TraceDuTour()
    sans_suite.noter("content", None, "Rien après.")
    sans_suite.noter("tool_calls", [])
    assert "debut_final" not in sans_suite.metadata()


def test_un_sous_agent_ne_garde_que_de_quoi_lire():
    outil = lambda n: {"type": "function", "function": {"name": n}}  # noqa: E731
    corps = sous_agents.alleger({"tools": [outil("read_file"), outil("write_file"), outil("mcp__hermes_ollama__cockpit_do")],
                                 "tool_choice": "auto", "max_tokens": 90_000})
    assert [o["function"]["name"] for o in corps["tools"]] == ["read_file"] and corps["max_tokens"] == sous_agents.SORTIE_MAX
    assert "tool_choice" not in sous_agents.alleger({"tools": [outil("write_file")], "tool_choice": "auto"})


def test_un_sous_agent_ne_relit_plus_les_conventions_du_dossier_a_chaque_demande():
    """5 079 jetons, dont 3 300 de règles pour un grand modèle : 37 s de lecture avant le premier geste (2026-12-25)."""
    outils = [{"type": "function", "function": {"name": n}} for n in ("read_file", "search_files")]
    demande = {"role": "user", "content": "Quel port ?"}
    systeme = {"role": "system", "content": "You are Hermes Agent.\nConversation started: Friday, December 25, 2026\nModel: m\n\n"
                                            "WORKSPACE PATH:\n/projets/a\nUse this exact path.\n# CLAUDE.md\n" + "règle " * 3000}
    rendu = sous_agents.alleger({"tools": outils, "messages": [systeme, demande]})["messages"]
    texte = rendu[0]["content"]
    assert texte.startswith(sous_agents.ROLE) and sous_agents.CONSIGNE in texte and rendu[1:] == [demande]
    assert "/projets/a" in texte and "December 25, 2026" in texte and "règle" not in texte and len(texte) < 700
    blocs = {"role": "system", "content": [{"type": "text", "text": systeme["content"]}]}
    assert sous_agents.alleger({"tools": outils, "messages": [blocs, demande]})["messages"] == rendu
    assert [m["role"] for m in sous_agents.alleger({"tools": outils, "messages": [demande]})["messages"]] == ["system", "user"]
    # Sans outil de fichiers, lui dire « lis-le avec read_file » serait un mensonge ; sans aucun outil, on ne touche à rien.
    web = [{"type": "function", "function": {"name": "web_search"}}]
    assert "read_file" not in sous_agents.alleger({"tools": web, "messages": [demande]})["messages"][0]["content"]
    assert sous_agents.alleger({"tools": [], "messages": [demande]})["messages"] == [demande]


def test_le_relais_des_sous_agents_refuse_une_autre_machine():
    assert asyncio.run(sous_agents.relayer("v1/models", "GET", b"", "192.168.1.9")).status_code == 403
