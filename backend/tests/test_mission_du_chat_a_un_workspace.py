"""« Convertir en mission » ne part plus sans workspace (2026-10-08).

L'incident : sans projet lié, le dialogue affichait « la mission partira
sans workspace » et la créait quand même — une mission dont rien ne se
vérifie sur le disque, l'avant/après de `verification.py` n'ayant rien à
comparer. Le dialogue propose désormais de créer le dossier ; cette route
le crée sous `~/Projects`, l'enregistre comme projet validé et le lie.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.conversation import routes


class _Magasin:
    def __init__(self):
        self.projets: dict[str, SimpleNamespace] = {}

    def trouver_par_racine(self, racine):
        return next((p for p in self.projets.values() if p.root_path == racine), None)

    def create(self, *, name, description, root_path):
        p = SimpleNamespace(id=f"p{len(self.projets) + 1}", name=name, root_path=root_path,
                            validation_status="unvalidated", validation_detail="")
        self.projets[p.id] = p
        return p

    def validate(self, ident):
        p = self.projets[ident]
        p.validation_status = "valid" if Path(p.root_path).is_dir() else "invalid"
        return p


@pytest.fixture
def chat(tmp_path, monkeypatch):
    magasin = _Magasin()
    liens: dict[str, str] = {}
    mgr = SimpleNamespace(get_session=lambda i: object() if i == "s1" else None,
                          set_project=lambda i, p: liens.__setitem__(i, p))
    monkeypatch.setattr(routes, "_get_manager", lambda: mgr)
    monkeypatch.setattr(routes, "_racine_des_projets", lambda: tmp_path / "Projects")
    monkeypatch.setattr("backend.projects.store.get_project_store", lambda: magasin)
    return SimpleNamespace(racine=tmp_path / "Projects", magasin=magasin, liens=liens)


def _creer(nom, session="s1"):
    return asyncio.run(routes.creer_espace_de_mission(session, {"nom": nom}))


def test_le_dossier_est_cree_valide_et_lie_a_la_conversation(chat):
    r = _creer("Pong Écran")
    assert r["success"] is True
    assert (chat.racine / "Pong Écran").is_dir()
    assert chat.magasin.projets[r["projet_id"]].validation_status == "valid"
    assert chat.liens == {"s1": r["projet_id"]}


@pytest.mark.parametrize("nom", ["../evasion", "a/b", ".cache", "", "x" * 81])
def test_un_nom_qui_serait_un_chemin_est_refuse(chat, nom):
    assert _creer(nom)["success"] is False
    assert not chat.racine.exists() or not any(chat.racine.iterdir())


def test_un_dossier_deja_rempli_n_est_pas_adopte_en_douce(chat):
    (chat.racine / "Existant").mkdir(parents=True)
    (chat.racine / "Existant" / "garde.txt").write_text("à moi")
    r = _creer("Existant")
    assert r["success"] is False
    assert "projets existants" in r["error"]
    assert chat.magasin.projets == {} and chat.liens == {}


def test_une_session_inconnue_ne_cree_rien(chat):
    assert _creer("Nouveau", session="inconnue")["success"] is False
    assert not (chat.racine / "Nouveau").exists()
