"""La barre rapide et « Envoyer à Hermes » (2026-12-26)."""
import base64
import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import envois

RACINE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rapide", RACINE / "packaging" / "rapide.py")
rapide = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rapide)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(envois, "_envois", {})
    app = FastAPI()
    app.include_router(envois.router)
    return TestClient(app)


def test_un_envoi_se_lit_une_seule_fois_et_expire(client, monkeypatch):
    i = client.post("/envois", json={"texte": "secret"}).json()["id"]
    assert client.get(f"/envois/{i}").json()["texte"] == "secret"
    assert client.get(f"/envois/{i}").status_code == 404
    i = client.post("/envois", json={"texte": "vieux"}).json()["id"]
    monkeypatch.setattr(envois, "GARDE_S", -1)
    assert client.get(f"/envois/{i}").status_code == 404


def test_la_memoire_reste_bornee(client):
    for n in range(20):
        client.post("/envois", json={"texte": str(n)})
    assert len(envois._envois) == envois.MAX_ENVOIS
    assert client.post("/envois", json={"texte": "  "}).status_code == 400


def test_un_fichier_part_par_son_contenu(tmp_path, monkeypatch):
    f = tmp_path / "note à moi.txt"
    f.write_text("bonjour")
    vus = []
    monkeypatch.setattr(rapide, "deposer", lambda e: vus.append(e) or "id1")
    monkeypatch.setattr(rapide, "ouvrir", vus.append)
    assert rapide.principal(["fichier", f"file://{f}"]) == 0
    assert vus[0]["pieces"] == [{"nom": "note à moi.txt", "donnees_b64": base64.b64encode(b"bonjour").decode()}]
    assert vus[1].endswith("/rapide?envoi=id1")


def test_eteint_il_le_dit(monkeypatch, capsys):
    monkeypatch.setattr(rapide.shutil, "which", lambda _n: None)
    monkeypatch.setattr(rapide, "deposer", lambda _e: (_ for _ in ()).throw(ConnectionRefusedError()))
    assert rapide.principal(["texte", "bonjour"]) == 1
    assert "éteint" in capsys.readouterr().err


def test_le_raccourci_s_ajoute_une_fois_sans_rien_remplacer(tmp_path, monkeypatch):
    monkeypatch.setattr(rapide.Path, "home", lambda: tmp_path)
    assert rapide.raccourci() == 1
    f = tmp_path / ".config/hypr/bindings.lua"
    f.parent.mkdir(parents=True)
    f.write_text("-- à moi\n")
    rapide.raccourci()
    une = f.read_text()
    rapide.raccourci()
    assert f.read_text() == une and une.startswith("-- à moi\n") and une.count("o.bind(") == 2
