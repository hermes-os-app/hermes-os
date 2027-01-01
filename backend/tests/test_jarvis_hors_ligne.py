"""Ce que le téléphone a noté PC éteint (2026-12-27)."""
from __future__ import annotations

import asyncio
import time

import pytest

from backend.quotidien import courses
from backend.jarvis import carnet as module_carnet
from backend.jarvis import hors_ligne


class _Cerveau:
    pret = False

    def __init__(self, demandes=None):
        self.pret, self._d = demandes is not None, demandes or []

    async def demandes(self, _t, _d):
        return self._d, ""


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path.joinpath(*p))
    (tmp_path / "jarvis").mkdir()
    module_carnet.remplacer(None)
    monkeypatch.setattr(hors_ligne, "cerveau", lambda: _Cerveau())
    yield
    module_carnet.remplacer(None)


def _recevoir(*entrees):
    return asyncio.run(hors_ligne.recevoir(list(entrees)))


def test_une_duree_compte_depuis_le_moment_ou_c_etait_dit():
    le = time.time() - 1800
    _recevoir({"id": "a", "texte": "rappelle-moi dans une heure de sortir le linge", "le": le})
    assert abs(module_carnet.carnet().rappels("rappel")[0]["echeance"] - (le + 3600)) < 61


def test_redonnee_apres_une_coupure_une_phrase_ne_se_range_pas_deux_fois():
    e = {"id": "a", "texte": "acheter du pain", "le": time.time()}
    assert _recevoir(e)[0]["dit"]
    assert _recevoir(e) == [{"id": "a", "texte": "acheter du pain", "dit": ""}]
    assert len(module_carnet.carnet().d["notes"]) == 1


def test_le_modele_range_a_sa_place_et_ne_retire_rien(monkeypatch):
    c = module_carnet.carnet()
    courses.ajouter(["sel"])
    monkeypatch.setattr(hors_ligne, "cerveau", lambda: _Cerveau([{"operation": "ajouter", "genre": "article", "objet": "du pain", "quand": ""},
                                                                 {"operation": "retirer", "genre": "article", "objet": "sel", "quand": ""}]))
    _recevoir({"id": "b", "texte": "du pain et enlève le sel", "le": time.time()})
    assert {a["texte"] for a in c.a_acheter()} == {"pain", "sel"}


def test_une_phrase_sans_identifiant_ou_vide_ne_casse_rien():
    assert _recevoir({"texte": "x"}, {"id": "c", "texte": "  ", "le": "?"}) == [{"id": "c", "texte": "", "dit": ""}]
