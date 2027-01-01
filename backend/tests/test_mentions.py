"""`@` dans le chat : le fichier cherché vient avant ce que git ignore, et son chemin est celui que l'agent sait ouvrir."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.conversation import mentions
from backend.security import dossiers_lecture


@pytest.fixture(autouse=True)
def _sans_dossiers(monkeypatch: pytest.MonkeyPatch):
    mentions._memoire.clear()
    monkeypatch.setattr(dossiers_lecture, "lister", lambda: [])


def _projet(racine: Path, *fichiers: str) -> str:
    for f in fichiers:
        (racine / f).parent.mkdir(parents=True, exist_ok=True)
        (racine / f).write_text("x")
    return str(racine)


def test_le_nom_exact_passe_avant_un_dossier_du_meme_nom(tmp_path: Path):
    racine = _projet(tmp_path, "src/main.py", "main/aide.txt", "docs/domain.md", "node_modules/main.js")
    assert [m["insertion"] for m in mentions.chercher("main", racine)] == ["src/main.py", "docs/domain.md", "main/aide.txt"]


def test_les_lettres_dans_l_ordre_suffisent(tmp_path: Path):
    racine = _projet(tmp_path, "ui/conversation-center.tsx", "ui/rail.tsx")
    assert [m["nom"] for m in mentions.chercher("cnvctr", racine)] == ["conversation-center.tsx"]


def test_git_dit_ce_qui_s_ignore(tmp_path: Path):
    racine = _projet(tmp_path, "app.py", "secret/app.key")
    (tmp_path / ".gitignore").write_text("secret/\n")
    subprocess.run(["git", "init", "-q", racine], check=True)
    assert [m["insertion"] for m in mentions.chercher("app", racine)] == ["app.py"]


def test_un_dossier_ouvert_en_lecture_donne_son_chemin_entier(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    coffre = _projet(tmp_path / "coffre", "Projets/Hermes OS.md")
    monkeypatch.setattr(dossiers_lecture, "lister", lambda: [{"nom": "Coffre", "chemin": coffre, "present": True}])
    (m,) = mentions.chercher("hermes", "")
    assert m["insertion"] == f"{coffre}/Projets/Hermes OS.md" and m["lieu"] == "Coffre"


def test_un_objet_de_hermes_os_se_cite_avec_son_identifiant(monkeypatch: pytest.MonkeyPatch):
    def panne():
        raise RuntimeError("Studio absent")

    mentions._objets.clear()
    monkeypatch.setattr(mentions, "_films", panne)
    monkeypatch.setattr(mentions, "_travaux", lambda: [
        {"nom": "Trier la liste", "chemin": "fact_1", "lieu": "Travail de l'Atelier", "insertion": "le travail fact_1", "genre": "travail"}])
    monkeypatch.setattr(mentions, "_modeles", lambda: [
        {"nom": "tri-coder", "chemin": "", "lieu": "Modèle", "insertion": "le modèle tri-coder", "genre": "modele"}])
    assert [o["genre"] for o in mentions.objets("tri")] == ["travail", "modele"]
    assert mentions.objets("fact_1")[0]["insertion"] == "le travail fact_1"
    assert mentions.objets("") == []
    mentions._objets.clear()
