"""Jeton d'API local (§9.3 Lot C, item 11).

L'incident empêché : n'importe quelle page ouverte dans le navigateur de
l'opérateur pouvait poster sur `127.0.0.1:8000` — lancer une mission,
écrire un fichier, et demain remplacer une clé d'API (§9.4) — et lire le
flux d'événements par WebSocket, que la politique d'origine ne couvre pas.

Ces tests passent par l'application réelle (`create_app`), pas par un
routeur isolé : c'est l'assemblage qui pose le garde, et un garde que
l'assemblage oublie est exactement le défaut « livré, testé, sans
appelant » que la roadmap redoute.
"""
from __future__ import annotations

import os
import stat

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.security import jeton_api


@pytest.fixture(scope="module")
def app():
    from backend.main import create_app
    return create_app()


def _sans_jeton(client: TestClient) -> TestClient:
    client.headers.pop("X-Hermes-Token", None)
    return client


def test_une_requete_sans_jeton_est_refusee(app):
    client = _sans_jeton(TestClient(app))
    r = client.get("/api/v1/system/assembly")
    assert r.status_code == 401
    # Même un POST « simple » — le cas qu'un formulaire tiers produit.
    r = client.post("/api/v1/missions", content="x",
                    headers={"Content-Type": "text/plain"})
    assert r.status_code == 401


def test_un_jeton_faux_est_refuse(app):
    client = _sans_jeton(TestClient(app))
    r = client.get("/api/v1/system/assembly", headers={"X-Hermes-Token": "faux"})
    assert r.status_code == 401


def test_le_bon_jeton_passe_par_les_deux_en_tetes(app):
    client = _sans_jeton(TestClient(app))
    jeton = os.environ["HERMES_API_TOKEN"]
    assert client.get("/api/v1/system/assembly",
                      headers={"X-Hermes-Token": jeton}).status_code == 200
    assert client.get("/api/v1/system/assembly",
                      headers={"Authorization": f"Bearer {jeton}"}).status_code == 200


def test_les_sondes_de_vie_restent_publiques_en_lecture_seulement(app):
    client = _sans_jeton(TestClient(app))
    assert client.get("/health").status_code == 200
    # 503 hors lifespan (service non démarré) : ce qui compte est que le
    # garde l'ait laissée passer.
    assert client.get("/api/v1/health").status_code != 401
    # Le script de session sonde en GET ; rien d'autre n'est exempté.
    assert client.post("/health").status_code == 401


def test_un_refus_porte_encore_ses_en_tetes_cors(app):
    """Sans eux, le Cockpit verrait une « erreur réseau » au lieu d'un 401."""
    client = _sans_jeton(TestClient(app))
    r = client.get("/api/v1/system/assembly",
                   headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 401
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_websocket_d_une_page_tierce_refusee(app):
    client = _sans_jeton(TestClient(app))
    with pytest.raises(WebSocketDisconnect) as refus:
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}):
            pass
    assert refus.value.code == 1008


def test_websocket_sans_origine_ni_jeton_refusee(app):
    client = _sans_jeton(TestClient(app))
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws"):
            pass


def test_websocket_du_cockpit_acceptee_par_son_origine(app):
    client = _sans_jeton(TestClient(app))
    with client.websocket_connect("/ws", headers={"Origin": "http://127.0.0.1:3000"}):
        pass


def test_websocket_acceptee_avec_jeton(app):
    client = TestClient(app)
    with client.websocket_connect("/ws"):
        pass


def test_jeton_cree_en_0600_puis_relu(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_API_TOKEN", raising=False)
    chemin = tmp_path / "hermes-os" / "api_token"
    premier = jeton_api.jeton(chemin)
    assert len(premier) >= 40
    assert stat.S_IMODE(chemin.stat().st_mode) == 0o600
    assert jeton_api.jeton(chemin) == premier


def test_jeton_trop_ouvert_resserre(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_API_TOKEN", raising=False)
    chemin = tmp_path / "api_token"
    chemin.write_text("abc\n")
    os.chmod(chemin, 0o644)
    assert jeton_api.jeton(chemin) == "abc"
    assert stat.S_IMODE(chemin.stat().st_mode) == 0o600


def test_aucun_interrupteur_ne_desactive_le_garde():
    """Un drapeau « off » finit toujours par rester posé. Si quelqu'un en
    ajoute un, ce test le nomme."""
    source = open(jeton_api.__file__, encoding="utf-8").read()
    for motif in ("HERMES_API_AUTH", "DISABLE", "desactiv"):
        assert motif not in source.split('"""', 2)[2], motif
