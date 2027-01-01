"""Une même alerte écrite 33 481 fois le 2026-12-22 sans que rien ne le dise à l'écran."""
from __future__ import annotations

import logging

from backend.logging import pannes
from backend.mobile import attente


class Horloge:
    t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _guetteur():
    h = Horloge()
    g = pannes.Guetteur(h)
    journal = logging.Logger("essai")
    journal.addHandler(g)
    return h, g, journal


def _planter(journal, nature=ValueError):
    try:
        raise nature("connexion refusée")
    except nature:
        journal.exception("Exception in ASGI application")


def test_une_alerte_isolee_ne_derange_personne():
    h, g, journal = _guetteur()
    for _ in range(pannes.SEUIL_ALERTE * 3):
        journal.warning("lent")
        h.t += pannes.FENETRE_S / 10  # dix par heure : du bruit ordinaire
    assert g.pannes() == []


def test_une_alerte_en_boucle_est_dite_une_fois_avec_son_compte():
    _h, g, journal = _guetteur()
    for i in range(300):
        journal.warning("colonne manquante %s", i % 2)
    [p] = g.pannes()
    assert p["fois"] == 300 and p["message"].startswith("colonne manquante") and not p["grave"]


def test_deux_exceptions_differentes_font_deux_pannes():
    """uvicorn journalise toutes les siennes au même endroit, sous la même phrase."""
    _h, g, journal = _guetteur()
    for _ in range(pannes.SEUIL_ERREUR):
        _planter(journal)
        _planter(journal, KeyError)
    assert len(g.pannes()) == 2 and all("connexion refusée" in p["message"] for p in g.pannes())


def test_la_panne_de_la_nuit_se_lit_le_matin_puis_s_efface():
    h, g, journal = _guetteur()
    for _ in range(pannes.SEUIL_ERREUR):
        _planter(journal)
    h.t += 8 * 3600
    [p] = g.pannes()
    assert p["finie"] and attente.de_hermes_os([p])[0]["urgence"] == attente.PLUS_TARD
    h.t += 5 * 3600
    assert g.pannes() == []


def test_les_erreurs_d_uvicorn_arrivent_au_guetteur():
    """Son journal ne remonte pas à la racine : 179 requêtes en échec y étaient restées le 2026-12-23."""
    g = pannes.guetter()
    try:
        for _ in range(pannes.SEUIL_ERREUR):
            _planter(logging.getLogger("uvicorn.error"))
        assert any("connexion refusée" in p["message"] for p in pannes.pannes())
        assert pannes.guetter() is g and logging.getLogger("uvicorn").handlers.count(g) == 1
    finally:
        for nom in ("", "uvicorn"):
            logging.getLogger(nom).removeHandler(g)
        pannes._guetteur = None
