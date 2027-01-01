"""Routes des profils et de l'installation : les refus se voient avant le fil."""
from __future__ import annotations

import io
import math
import struct
import time
import wave

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.voice import profils as vp
from backend.voice import routes as vr


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(vr.router)
    return TestClient(app)


def wav(duree=4.0):
    s = io.BytesIO()
    with wave.open(s, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(int(duree * 16000))))
    return s.getvalue()


def test_cycle_de_vie_d_un_profil(client):
    p = client.post("/voice/profils", json={"nom": "Alice", "origine": "description", "description": "voix douce"}).json()["profil"]
    assert client.get("/voice/profils").json()["profils"][0]["id"] == p["id"]
    assert client.patch(f"/voice/profils/{p['id']}", json={"nom": "Bob"}).json()["profil"]["nom"] == "Bob"
    assert client.post(f"/voice/profils/{p['id']}/defaut").status_code == 200
    assert client.delete(f"/voice/profils/{p['id']}").status_code == 409  # par défaut
    assert client.get("/voice/profils/" + "0" * 32).status_code == 404
    assert client.get("/voice/profils/..%2F..%2Fx").status_code in (404, 422)


def test_clonage_sans_consentement_est_refuse(client):
    r = client.post("/voice/profils", json={"nom": "C", "origine": "echantillon"})
    assert r.status_code == 422 and "consent" in r.json()["detail"]


def test_reference_invalide_refusee_et_valide_acceptee(client):
    p = client.post("/voice/profils", json={"nom": "C", "origine": "echantillon", "consentement": True}).json()["profil"]
    mauvais = client.post(f"/voice/profils/{p['id']}/reference", files={"fichier": ("a.wav", b"pas un wav")})
    assert mauvais.status_code == 422
    bon = client.post(f"/voice/profils/{p['id']}/reference", files={"fichier": ("a.wav", wav())},
                      data={"transcription": "bonjour"})
    assert bon.json()["profil"]["reference"]["duree_s"] == 4.0
    assert client.get(f"/voice/profils/{p['id']}/reference").content[:4] == b"RIFF"


def test_creation_sans_moteur_pret_repond_503(client):
    """Qwen3-TTS n'est pas installé : la route le dit, elle ne simule rien."""
    p = client.post("/voice/profils", json={"nom": "D", "origine": "description", "description": "grave"}).json()["profil"]
    r = client.post(f"/voice/profils/{p['id']}/creation", json={"texte": "Bonjour"})
    assert r.status_code == 503 and "indisponible" in r.json()["detail"]


def test_installation_refus_visibles_avant_le_fil(client, monkeypatch):
    # Qwen3-TTS et Pocket TTS ont été épinglés le 2026-10-28 : le refus « non épinglé » se vérifie donc sur un
    # manifeste dont on retire les révisions, le contrat (refus visible avant le fil) restant le même.
    from backend.voice import installation

    vrai = installation.manifeste
    monkeypatch.setattr(installation, "manifeste", lambda: {
        k: {**m, "poids": [{**p, "revision": None, "fichiers": []} for p in m.get("poids", [])]}
        for k, m in vrai().items()})
    assert client.post("/voice/moteurs/pocket_tts/installation").status_code == 409
    assert client.post("/voice/moteurs/inconnu/installation").status_code == 404
    r = client.post("/voice/moteurs/qwen3_tts/installation")
    assert r.status_code == 409 and "épinglé" in r.json()["detail"]
    assert client.get("/voice/moteurs/qwen3_tts/installation").json()["statut"] == "non_installe"


def test_preparer_le_rendu_pocket_refuse_avant_le_fil(client):
    """Pont Qwen3-TTS → Pocket TTS : pas de tâche lancée pour un profil absent ou sans référence audio."""
    assert client.post("/voice/profils/" + "0" * 32 + "/rendus/pocket_tts").status_code == 404
    p = client.post("/voice/profils", json={"nom": "Alice", "origine": "description", "description": "douce"}).json()["profil"]
    r = client.post(f"/voice/profils/{p['id']}/rendus/pocket_tts")
    assert r.status_code == 422 and "référence" in r.json()["detail"]


def test_l_etat_d_un_moteur_suit_le_manifeste_pas_l_etat_ecrit(client, monkeypatch):
    """Pocket TTS, installé avant son épinglage (2026-10-28), s'affichait « non épinglé » : l'état écrit à
    l'installation écrasait le manifeste."""
    from backend.voice import installation

    installation._ecrire_etat("pocket_tts", statut="installe", epingle=False)
    assert client.get("/voice/moteurs/pocket_tts/installation").json()["epingle"] is installation.epingle(
        installation._moteur("pocket_tts"))
