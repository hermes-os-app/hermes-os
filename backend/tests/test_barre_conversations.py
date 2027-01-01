"""La barre des conversations (lot 5, 2026-10-14).

Incidents empêchés : un renommage rangé dans `title` disparaissait au tour
suivant (`sync` le recalcule à chaque écriture) ; supprimer une conversation
pendant qu'un tour génère la faisait renaître avec un seul message, écrit
par le `finally` du tour ; l'indicateur « génère » lu sur `status`, qui
reste `processing` après un arrêt brutal.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from backend.connectors.ollama_client import OllamaClient, StreamChunk
from backend.conversation import routes as conv_routes
from backend.conversation import tours as tours_mod
from backend.core.agent_registry import get_agent_registry
from backend.core.config import get_settings
from backend.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    async def reponse(self, model, messages, **kwargs):
        for t in ("Le ", "ciel ", "est ", "bleu."):
            await asyncio.sleep(0.01)
            yield StreamChunk("content", t)

    async def rien(self):
        return []

    monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "hermes.db"))
    monkeypatch.setattr(OllamaClient, "chat_events", reponse)
    monkeypatch.setattr(OllamaClient, "list_running_models", rien)
    monkeypatch.setattr(OllamaClient, "list_local_models", rien)
    get_settings.cache_clear()
    get_agent_registry.cache_clear()
    tours_mod.reset_pour_tests()
    conv_routes._manager = None
    with TestClient(create_app()) as c:
        yield c
    conv_routes._manager = None
    tours_mod.reset_pour_tests()
    get_settings.cache_clear()
    get_agent_registry.cache_clear()


def _tour(client, message, session_id=""):
    r = client.post("/api/v1/conversation/stream",
                    json={"message": message, "session_id": session_id, "harnais": False})
    lignes = [json.loads(l) for l in r.text.splitlines() if l.strip()]
    return lignes[0]["session_id"]


def _liste(client, **params):
    return client.get("/api/v1/conversation/sessions", params=params).json()["sessions"]


def test_le_titre_choisi_survit_aux_tours_suivants(client):
    sid = _tour(client, "Quelle couleur a le ciel ?")
    r = client.patch(f"/api/v1/conversation/{sid}", json={"titre": "  Météo   du jour "}).json()
    assert r["session"]["title"] == "Météo du jour"
    assert r["session"]["title_auto"] == "Quelle couleur a le ciel ?"

    _tour(client, "Et la nuit ?", sid)

    ligne = next(s for s in _liste(client) if s["session_id"] == sid)
    assert ligne["title"] == "Météo du jour"
    # `null` rend le titre dérivé.
    client.patch(f"/api/v1/conversation/{sid}", json={"titre": None})
    assert next(s for s in _liste(client) if s["session_id"] == sid)["title"] == "Quelle couleur a le ciel ?"


def test_archiver_epingler_et_filtrer(client):
    a = _tour(client, "première")
    b = _tour(client, "seconde")
    client.patch(f"/api/v1/conversation/{a}", json={"epingle": True})
    assert [s["session_id"] for s in _liste(client)][0] == a       # épinglée en tête

    client.patch(f"/api/v1/conversation/{b}", json={"archive": True})
    assert b not in {s["session_id"] for s in _liste(client)}
    assert [s["session_id"] for s in _liste(client, archivees="oui")] == [b]
    assert {a, b} <= {s["session_id"] for s in _liste(client, archivees="toutes")}


def test_la_recherche_porte_sur_les_contenus_et_dit_ou(client):
    sid = _tour(client, "Parle-moi des volcans")
    trouves = _liste(client, q="bleu")                              # dans la réponse
    assert [s["session_id"] for s in trouves] == [sid]
    assert "bleu" in trouves[0]["extrait"]
    assert _liste(client, q="volcans")[0]["session_id"] == sid     # dans le titre
    assert _liste(client, q="%") == []                              # joker échappé


def test_annoter_valide_ses_entrees(client):
    sid = _tour(client, "x")
    assert client.patch(f"/api/v1/conversation/{sid}", json={}).status_code == 422
    assert client.patch(f"/api/v1/conversation/{sid}", json={"archive": "oui"}).status_code == 422
    assert client.patch("/api/v1/conversation/inconnue", json={"epingle": True}).status_code == 404


def test_l_export_rend_ce_qui_est_enregistre(client):
    sid = _tour(client, "Quelle couleur a le ciel ?")
    md = client.get(f"/api/v1/conversation/{sid}/export?format=md")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    assert "Quelle couleur a le ciel ?" in md.text and "Le ciel est bleu." in md.text
    js = client.get(f"/api/v1/conversation/{sid}/export?format=json").json()
    assert [m["role"] for m in js["messages"]] == ["user", "hermes"]
    assert client.get("/api/v1/conversation/inconnue/export").status_code == 404


def test_la_suppression_est_refusee_pendant_une_generation(client):
    sid = _tour(client, "x")

    class Faux:
        id = "tour_faux"
        modele, attend_accord = "tiel-essai", True
    reg = tours_mod.registre()
    reg._actifs[sid] = "tour_faux"
    reg._tours["tour_faux"] = Faux()                                # type: ignore[assignment]
    try:
        r = client.delete(f"/api/v1/conversation/{sid}")
        assert r.status_code == 409 and r.json()["tour_actif"] == "tour_faux"
        assert next(s for s in _liste(client) if s["session_id"] == sid)["generating"] is True
    finally:
        reg._actifs.pop(sid, None)
        reg._tours.pop("tour_faux", None)

    assert client.delete(f"/api/v1/conversation/{sid}").json()["deleted"] is True
    assert client.get(f"/api/v1/conversation/{sid}/tours").json()["tours"] == []


def test_une_session_ouverte_sans_message_n_encombre_pas_la_barre(client):
    """Incident 2026-10-14 : 187 des 301 conversations en base n'avaient
    aucun message — chaque navigateur neuf et chaque « Nouvelle
    conversation » en persistait une — et la barre se remplissait de
    « Conversation sans message »."""
    vide = client.post("/api/v1/conversation/start", json={}).json()["session_id"]
    pleine = _tour(client, "Quelle couleur a le ciel ?")
    ids = [s["session_id"] for s in _liste(client)]
    assert pleine in ids and vide not in ids
    # Rien n'est supprimé : la session vide reste ouvrable.
    assert client.get(f"/api/v1/conversation/{vide}").status_code == 200
