"""Partir avec ses données : tout est là, lisible, sans secret ni fichier étranger (2026-12-31)."""
from __future__ import annotations

import asyncio
import json
import zipfile
from types import SimpleNamespace

from backend.core import etat
from backend.sauvegardes import lisible, routes


def _session(texte):
    return SimpleNamespace(created_at="2026-12-01", messages=[SimpleNamespace(role="user", content=texte, timestamp="t", metadata={"secret": "x", "model": "m"})])


def test_tout_part_en_fichiers_ordinaires(tmp_path, monkeypatch):
    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path.joinpath(*p))
    (tmp_path / "papiers").mkdir()
    (tmp_path / "papiers" / "facture.pdf").write_bytes(b"pdf")
    (tmp_path / "cle_privee.pem").write_text("SECRET")
    (tmp_path / "papiers" / "lien.pem").symlink_to(tmp_path / "cle_privee.pem")
    sessions = {"a": _session("Bonjour"), "b": _session("Encore"), "vide": SimpleNamespace(messages=[])}
    gestion = SimpleNamespace(get_session=sessions.get, list_sessions=lambda n, archivees: [
        {"session_id": i, "title": "Même titre", "created_at": "2026-12-01T10:00"} for i in sessions])
    monkeypatch.setattr("backend.conversation.routes._get_manager", lambda: gestion)

    async def souvenirs():
        return [SimpleNamespace(model_dump=lambda mode: {"content": "aime le thé", "type": "preference", "created_at": "2026-12-02"})]

    async def projets(*a):
        return [SimpleNamespace(id="p", model_dump=lambda mode: {"id": "p", "root_path": "/p"})]

    monkeypatch.setattr("backend.api.routes.memory.list_memory", souvenirs)
    monkeypatch.setattr("backend.api.routes.projects.list_projects", projets)
    monkeypatch.setattr("backend.projects.documents.lister", lambda i, avec_contenu: [{"nom": "notes.md", "contenu": "x"}])
    monkeypatch.setattr("backend.jarvis.carnet.carnet", lambda: SimpleNamespace(public=lambda: {"notes": ["pain"]}))
    chemin, compte = lisible.faire()
    z = zipfile.ZipFile(chemin)
    assert compte == {"conversations": 2, "souvenirs": 1, "projets": 1, "fichiers": 1}
    assert {n for n in z.namelist() if "/" in n} == {"conversations/2026-12-01-Même-titre.md", "conversations/2026-12-01-Même-titre-2.md", "papiers/facture.pdf"}
    assert "Bonjour" in z.read("conversations/2026-12-01-Même-titre.md").decode() and "aime le thé" in z.read("souvenirs.md").decode()
    assert json.loads(z.read("projets.json"))[0]["documents"][0]["nom"] == "notes.md"
    assert not any(b"SECRET" in z.read(n) or b'"secret"' in z.read(n) for n in z.namelist())


def test_le_fichier_disparait_une_fois_parti(tmp_path, monkeypatch):
    f = tmp_path / "export.zip"
    f.write_bytes(b"zip")
    monkeypatch.setattr(lisible, "faire", lambda: (f, {}))
    reponse = routes.exporter()
    asyncio.run(reponse.background())
    assert not f.exists()
