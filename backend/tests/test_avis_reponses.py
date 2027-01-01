"""§9.3 Lot D, item 20 — l'avis de l'opérateur sur une réponse.

L'écart qu'il ferme : aucune donnée ne disait qu'une réponse de
l'Assistant était utile ou non, selon l'opérateur. Sans elle, l'item 21
(ajuster routage et catalogue sous approbation) n'aurait que des bancs
choisis pour se décider.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.conversation import routes, tour_par_l_agent
from backend.conversation.conversation_manager import ConversationManager
from backend.conversation.conversation_store import SqliteConversationStore
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    m = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
    monkeypatch.setattr(routes, "_manager", m)
    return m


def _un_tour(mgr, meta):
    session_id, _, _ = mgr.begin_stream("", "salut")
    position = mgr.finish_stream(session_id, "bonjour", metadata=meta)
    return session_id, position


def test_finish_stream_rend_la_position_de_la_reponse(mgr):
    session_id, position = _un_tour(mgr, {"model": "m"})
    assert position == 1
    assert mgr.get_session(session_id).messages[position].content == "bonjour"


def test_une_reponse_vide_n_a_pas_de_position(mgr):
    session_id, _, _ = mgr.begin_stream("", "salut")
    assert mgr.finish_stream(session_id, "   ") is None


def test_l_avis_porte_ce_qui_a_produit_la_reponse(client, mgr):
    session_id, position = _un_tour(mgr, {"model": "ornith", "role": "standard",
                                          "task_type": "conversation",
                                          "runtime": "hermes-agent-acp"})
    r = client.post(f"/api/v1/conversation/{session_id}/avis",
                    json={"message_index": position, "note": 1})
    assert r.status_code == 200, r.text
    assert r.json() | {"id": None} == {"id": None, "note": 1, "modele": "ornith",
                                       "moteur": "hermes-agent-acp",
                                       "type_tache": "conversation"}


def test_revoter_remplace_l_avis(client, mgr):
    session_id, position = _un_tour(mgr, {"model": "m"})
    client.post(f"/api/v1/conversation/{session_id}/avis", json={"message_index": position, "note": 1})
    client.post(f"/api/v1/conversation/{session_id}/avis", json={"message_index": position, "note": -1})
    assert client.get(f"/api/v1/conversation/{session_id}/avis").json()["avis"] == {str(position): -1}


def test_on_ne_note_pas_un_message_de_l_operateur(client, mgr):
    session_id, _ = _un_tour(mgr, {"model": "m"})
    r = client.post(f"/api/v1/conversation/{session_id}/avis", json={"message_index": 0, "note": 1})
    assert r.status_code == 422


def test_une_note_hors_du_pouce_est_refusee(client, mgr):
    session_id, position = _un_tour(mgr, {"model": "m"})
    r = client.post(f"/api/v1/conversation/{session_id}/avis",
                    json={"message_index": position, "note": 5})
    assert r.status_code == 422


def test_un_ancien_tour_sans_moteur_vient_du_chemin_direct(client, mgr):
    session_id, position = _un_tour(mgr, {"model": "m"})
    assert client.post(f"/api/v1/conversation/{session_id}/avis",
                       json={"message_index": position, "note": -1}).json()["moteur"] == "direct"


def test_le_taux_n_est_rendu_qu_a_partir_de_cinq_avis(client, mgr):
    for i in range(5):
        session_id, position = _un_tour(mgr, {"model": "m5", "runtime": "direct"})
        client.post(f"/api/v1/conversation/{session_id}/avis",
                    json={"message_index": position, "note": 1 if i < 4 else -1})
    session_id, position = _un_tour(mgr, {"model": "m1", "runtime": "direct"})
    client.post(f"/api/v1/conversation/{session_id}/avis", json={"message_index": position, "note": 1})

    groupes = {g["modele"]: g for g in client.get("/api/v1/conversation/avis/statistiques").json()["groupes"]}
    assert groupes["m5"]["avis"] == 5 and groupes["m5"]["taux_utile"] == 0.8
    assert groupes["m1"]["taux_utile"] is None


def test_le_done_du_harnais_donne_la_position(mgr, monkeypatch, tmp_path):
    """Sans elle, le client n'a rien à quoi rattacher son pouce : ses
    propres identifiants de message sont aléatoires et meurent avec la page."""
    from backend.ral.adapters.hermes_agent_acp import Tour
    import backend.ral.adapters.sessions_de_mission as sess

    class _Registre:
        async def tour(self, cle, workspace, texte, *, amorce="", modele="", delai=0,
                       au_fil_de_l_eau=None):
            au_fil_de_l_eau("reponse", "voila")
            return Tour(texte="voila", stop="end_turn")

    monkeypatch.setattr(sess, "registre", lambda: _Registre())
    session_id, model_messages, intent = mgr.begin_stream("", "salut")

    async def scenario():
        reponse = await tour_par_l_agent._repondre_par_le_harnais(
            mgr, session_id, "salut", intent, model_messages,
            project_id="p-1", project_root=str(tmp_path))
        return [json.loads(l) async for l in reponse.body_iterator]

    done = next(l for l in asyncio.run(scenario()) if l["kind"] == "done")
    assert done["message_index"] == 1
    assert mgr.get_session(session_id).messages[1].metadata["runtime"] == "hermes-agent-acp"


def test_les_routes_d_avis_passent_avant_le_fourre_tout(client):
    """`GET /conversation/{session_id}` avalerait `/avis/statistiques`."""
    r = client.get("/api/v1/conversation/avis/statistiques")
    assert r.status_code == 200 and "groupes" in r.json()


def test_l_historique_donne_la_position_reelle_meme_tronque(mgr):
    """L'historique ne rend que les derniers messages : l'indice dans la
    page n'est pas la position dans la session, que l'avis désigne."""
    session_id, _ = _un_tour(mgr, {"model": "m"})
    mgr.begin_stream(session_id, "encore")
    mgr.finish_stream(session_id, "réponse 2", metadata={"model": "m"})
    page = mgr.get_history(session_id, limit=2)
    assert [(m["index"], m["content"]) for m in page] == [(2, "encore"), (3, "réponse 2")]
