"""Espaces projet : documentaires, instructions, documents (lot 6, 2026-10-14).

Ce que ces tests empêchent :
- un projet sans dossier de travail qui ne pourrait rien porter ;
- une association conversation ↔ projet prise pour une permission de
  fichier (le contexte projet ne lit jamais le dossier de travail) ;
- un document altéré, remplacé par un lien ou disparu, injecté quand même ;
- une injection non bornée, ou dont l'inspecteur ne dirait pas ce qui est
  réellement parti.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.core.config import get_settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.main import create_app

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "hermes.db"))
    monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def _projet(client, **corps):
    r = client.post("/api/v1/projects", json={"name": "Recherche", **corps})
    assert r.status_code == 200, r.text
    return r.json()


def test_un_projet_documentaire_existe_sans_dossier(client):
    p = _projet(client, kind="documentaire", instructions="Réponds en français, cite tes sources.")
    assert p["kind"] == "documentaire" and p["root_path"] is None
    assert p["instructions"].startswith("Réponds")
    assert client.post("/api/v1/projects", json={"name": "x", "kind": "magique"}).status_code == 400


def test_documents_texte_seulement_et_bornes(client):
    pid = _projet(client, kind="documentaire")["id"]
    ok = client.post(f"/api/v1/projects/{pid}/documents", json={"nom": "notes.md", "contenu": "# Plan\nA puis B"})
    assert ok.status_code == 200 and ok.json()["document"]["etat"] == "intact"
    assert client.post(f"/api/v1/projects/{pid}/documents",
                       json={"nom": "image.png", "contenu": "x"}).status_code == 400
    assert client.post(f"/api/v1/projects/{pid}/documents",
                       json={"nom": "../../etc/passwd.md", "contenu": "x"}).json()["document"]["nom"] == "passwd.md"
    assert [d["nom"] for d in client.get(f"/api/v1/projects/{pid}/documents").json()["documents"]] == ["notes.md", "passwd.md"]


def test_un_document_altere_ou_remplace_par_un_lien_n_est_pas_injecte(client, tmp_path):
    from backend.projects import documents

    pid = _projet(client, kind="documentaire")["id"]
    a = client.post(f"/api/v1/projects/{pid}/documents", json={"nom": "a.md", "contenu": "alpha"}).json()["document"]
    b = client.post(f"/api/v1/projects/{pid}/documents", json={"nom": "b.md", "contenu": "beta"}).json()["document"]
    dossier = documents._dossier(pid)
    (dossier / f"{a['id']}.md").write_text("alpha modifié en douce")
    cible = tmp_path / "secret.md"
    cible.write_text("secret")
    (dossier / f"{b['id']}.md").unlink()
    (dossier / f"{b['id']}.md").symlink_to(cible)

    etats = {d["nom"]: d["etat"] for d in client.get(f"/api/v1/projects/{pid}/documents").json()["documents"]}
    assert etats == {"a.md": "altere", "b.md": "lien_refuse"}
    ctx = client.get(f"/api/v1/projects/{pid}/contexte").json()
    assert ctx["texte"] == ""                      # rien d'intact, rien d'injecté
    assert {d["etat"] for d in ctx["rapport"]["documents"]} == {"omis"}
    assert "secret" not in ctx["texte"]


def test_l_injection_est_bornee_et_rapportee(client):
    from backend.projects.contexte import contexte_projet

    pid = _projet(client, kind="documentaire", instructions="Consigne.")["id"]
    client.post(f"/api/v1/projects/{pid}/documents", json={"nom": "long.md", "contenu": "x" * 5000})
    client.post(f"/api/v1/projects/{pid}/documents", json={"nom": "suite.md", "contenu": "y" * 5000})
    texte, rapport = contexte_projet(pid, budget=3000)
    assert len(texte) <= 3000 + 200
    assert rapport["instructions"]["etat"] == "complet"
    assert [d["etat"] for d in rapport["documents"]] == ["tronque", "omis"]
    assert rapport["documents"][1]["raison"] == "budget de contexte épuisé"
    assert rapport["injecte_car"] == len(texte)


def test_le_contexte_projet_ne_lit_jamais_le_dossier_de_travail(client, tmp_path):
    from backend.projects.contexte import contexte_projet

    dossier = tmp_path / "code"
    dossier.mkdir()
    (dossier / "README.md").write_text("CONTENU DU DÉPÔT")
    pid = _projet(client, root_path=str(dossier), instructions="Style PEP 8.")["id"]
    texte, rapport = contexte_projet(pid)
    assert "Style PEP 8." in texte and "CONTENU DU DÉPÔT" not in texte
    assert rapport["type"] == "code" and rapport["documents"] == []
