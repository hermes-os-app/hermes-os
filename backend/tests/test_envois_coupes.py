"""Un message coupé en plein envoi ne repart pas tout seul, un message parti ne repart jamais (2026-12-31)."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services import envois_coupes as E, telegram


@pytest.fixture(autouse=True)
def bac(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "_fichier", lambda: tmp_path / "envois.json")
    monkeypatch.setattr(E, "_a_nous", set())
    monkeypatch.setattr(telegram, "config", lambda: ({"token": "t", "chat_id": 1}, None))
    return tmp_path


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(E.router)
    return TestClient(app)


def _couper(monkeypatch, texte="Bonjour", cle="briefing:a.md"):
    """Le processus meurt pendant l'envoi : ni retour, ni `finally`. On rejoue l'état qu'il laisse sur le disque."""
    E._ecrire({cle: {"etat": "en_vol", "le": 1.0, "titre": "Briefing", "texte": texte}})


def test_un_briefing_parti_ne_repart_pas_au_redemarrage(monkeypatch):
    partis = []
    monkeypatch.setattr(telegram, "envoyer_briefing", lambda t, o, c: partis.append(t) or {"envoye": True, "message_id": 4})
    assert telegram.envoyer("Bonjour", None, cle="briefing:a.md")["message_id"] == 4
    assert telegram.envoyer("Bonjour", None, cle="briefing:a.md") == {"envoye": True, "deja_parti": True}
    assert partis == ["Bonjour"]


def test_coupe_en_plein_envoi_il_attend_une_decision(monkeypatch, client):
    partis = []
    monkeypatch.setattr(telegram, "envoyer_briefing", lambda t, o, c: partis.append(t) or {"envoye": True})
    _couper(monkeypatch)
    r = telegram.envoyer("Bonjour", None, cle="briefing:a.md")
    assert not r["envoye"] and "Foyer" in r["raison"] and partis == []
    assert client.get("/envois-coupes").json()["envois"] == [{"id": "briefing:a.md", "le": 1.0, "titre": "Briefing"}]
    assert client.post("/envois-coupes/briefing:a.md/renvoyer").status_code == 200
    assert partis == ["Bonjour"] and client.get("/envois-coupes").json()["envois"] == []
    assert client.post("/envois-coupes/briefing:a.md/renvoyer").status_code == 404, "deux clics, un seul envoi"


def test_oublier_le_tient_pour_arrive(monkeypatch, client):
    monkeypatch.setattr(telegram, "envoyer_briefing", lambda *a: pytest.fail("ne doit pas partir"))
    _couper(monkeypatch)
    assert client.post("/envois-coupes/briefing:a.md/oublier").status_code == 200
    assert telegram.envoyer("Bonjour", None, cle="briefing:a.md")["deja_parti"]


def test_un_refus_ne_bloque_pas_l_essai_suivant(monkeypatch, bac):
    reponses = iter([{"envoye": False, "raison": "refus"}, {"envoye": True}])
    monkeypatch.setattr(telegram, "envoyer_briefing", lambda *a: next(reponses))
    assert not telegram.envoyer("Bonjour", None, cle="k")["envoye"]
    assert telegram.envoyer("Bonjour", None, cle="k")["envoye"]
    assert "Bonjour" not in (bac / "envois.json").read_text(), "le texte ne reste pas une fois parti"


def test_ce_qui_part_en_ce_moment_n_est_pas_un_envoi_coupe(monkeypatch):
    vus = []
    monkeypatch.setattr(telegram, "envoyer_briefing", lambda *a: vus.append(E.coupes()) or {"envoye": True})
    telegram.envoyer("Bonjour", None)
    assert vus == [[]] and json.loads(E._fichier().read_text()) == {}
