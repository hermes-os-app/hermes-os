"""Préparation d'une demande pour Mission ou Objectif (2026-10-16).

Le défaut : une demande d'un trait partait telle quelle au planificateur,
sans critère de réussite, sans contrainte nommée, et — pour un objectif
autonome — sans condition d'arrêt. Ces tests vérifient la **qualité** de ce
que la préparation produit (rien de perdu, rien d'inventé, rien de répété,
pas de remplissage) et qu'elle atteint le bon flux d'exécution.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.runs.preparation_demande import (
    ARRET_OBJECTIF,
    VALIDATION_MISSION,
    DemandeInvalide,
    preparer,
)

PROJET = {"nom": "club", "chemin": "/home/op/Projects/club"}

EXEMPLES = {
    "site": ("Crée un site vitrine pour le club de tennis.\n"
             "Il doit afficher les horaires et un formulaire de contact.\n"
             "Ne pas utiliser de framework JavaScript.\n"
             "1. créer index.html\n2. ajouter le style\n"
             "La page s'affiche sans erreur dans le navigateur."),
    "bug": ("Corrige le calcul de TVA dans facture.py : il arrondit au centime inférieur. "
            "Les tests de tests/test_facture.py doivent passer. Sans changer l'API publique."),
    "court": "Ajoute un README",
    "structure": ("Objectif : migrer la base vers SQLite\nContexte :\n- base actuelle en JSON\n"
                  "Contraintes :\n- garder les identifiants\nCritères de réussite :\n"
                  "- toutes les entrées relues après migration"),
}


def _lignes_utiles(texte: str) -> list[str]:
    return [l.strip(" -") for l in texte.splitlines() if l.strip()]


@pytest.mark.parametrize("nom", sorted(EXEMPLES))
@pytest.mark.parametrize("mode", ["mission", "objectif"])
def test_aucun_mot_de_l_operateur_n_est_perdu(nom, mode):
    texte = EXEMPLES[nom]
    sortie = preparer(mode, texte, projet=PROJET).texte
    for morceau in ("index.html", "TVA", "README", "SQLite", "identifiants", "horaires",
                    "framework JavaScript", "API publique", "tests/test_facture.py"):
        if morceau in texte:
            assert morceau in sortie, (mode, nom, morceau)


@pytest.mark.parametrize("mode", ["mission", "objectif"])
def test_la_premiere_ligne_reste_l_objectif(mode):
    # Elle devient le titre d'une mission et la première chose que
    # l'interpréteur d'un objectif lit : jamais un intitulé de section.
    p = preparer(mode, EXEMPLES["site"], projet=PROJET)
    assert p.texte.splitlines()[0] == "Crée un site vitrine pour le club de tennis."


def test_une_mission_a_contraintes_criteres_etapes_et_validation():
    t = preparer("mission", EXEMPLES["site"], projet=PROJET).texte
    for titre in ("Contexte :", "Étapes :", "Contraintes :", "Critères de réussite :", "Validation :"):
        assert titre in t
    assert "1. créer index.html" in t
    contraintes = t.split("Contraintes :")[1].split("\n\n")[0]
    assert "Ne pas utiliser de framework" in contraintes
    criteres = t.split("Critères de réussite :")[1].split("\n\n")[0]
    # « sans erreur » est un critère, pas une contrainte.
    assert "sans erreur" in criteres and "horaires" in criteres
    assert VALIDATION_MISSION[0] in t


def test_un_objectif_a_perimetre_strategie_erreurs_arret_et_verification():
    t = preparer("objectif", EXEMPLES["bug"], projet=PROJET).texte
    for titre in ("Périmètre d'autonomie :", "Stratégie :", "Gestion des erreurs :",
                  "Conditions d'arrêt :", "Vérification du résultat :"):
        assert titre in t
    assert ARRET_OBJECTIF[0] in t
    verification = t.split("Vérification du résultat :")[1]
    assert "tests/test_facture.py" in verification
    perimetre = t.split("Périmètre d'autonomie :")[1].split("\n\n")[0]
    assert "API publique" in perimetre


def test_ce_qui_manque_est_signale_jamais_invente():
    p = preparer("mission", EXEMPLES["court"])
    assert "Critères de réussite" not in p.texte  # aucun critère fabriqué
    assert any("critère de réussite" in m for m in p.manques)
    assert any("projet" in m.lower() for m in p.manques)
    assert any("court" in m for m in p.manques)


@pytest.mark.parametrize("nom", sorted(EXEMPLES))
@pytest.mark.parametrize("mode", ["mission", "objectif"])
def test_repreparer_ne_duplique_rien(nom, mode):
    une = preparer(mode, EXEMPLES[nom], projet=PROJET).texte
    assert preparer(mode, une, projet=PROJET).texte == une
    lignes = _lignes_utiles(une)
    assert len(lignes) == len(set(lignes)), "une ligne répétée"


@pytest.mark.parametrize("nom", sorted(EXEMPLES))
def test_pas_de_remplissage(nom):
    # Les consignes fixes sont courtes : la préparation ajoute un cadre, pas
    # des pages. Borne mesurée sur ces exemples, avec marge.
    texte = EXEMPLES[nom]
    for mode in ("mission", "objectif"):
        sortie = preparer(mode, texte, projet=PROJET).texte
        assert len(sortie) <= len(texte) + 900, (mode, len(texte), len(sortie))


def test_une_demande_deja_structuree_est_reconnue_et_respectee():
    p = preparer("mission", EXEMPLES["structure"])
    assert p.deja_structuree
    assert p.texte.splitlines()[0] == "migrer la base vers SQLite"
    assert "- garder les identifiants" in p.texte.split("Contraintes :")[1]


def test_le_passage_d_un_mode_a_l_autre_garde_les_sections():
    mission = preparer("mission", EXEMPLES["site"], projet=PROJET).texte
    objectif = preparer("objectif", mission, projet=PROJET).texte
    assert "Ne pas utiliser de framework JavaScript." in objectif.split("Périmètre d'autonomie :")[1]
    verification = objectif.split("Vérification du résultat :")[1]
    assert "horaires" in verification
    assert VALIDATION_MISSION[0] not in verification  # consigne de mission, pas un critère


@pytest.mark.parametrize("mode,texte,motif", [
    ("debug", "x", "mode inconnu"), ("mission", "   ", "vide"), ("mission", "x" * 20_001, "trop longue"),
])
def test_une_demande_invalide_est_refusee(mode, texte, motif):
    with pytest.raises(DemandeInvalide, match=motif):
        preparer(mode, texte)


# ── le bon flux ──────────────────────────────────────────────────────


def test_la_route_rend_une_proposition_sans_rien_lancer(monkeypatch):
    from backend.mission import routes as mission_routes
    from backend.runs import routes_executions as re_

    lances: list = []
    monkeypatch.setattr(mission_routes, "create_mission", lambda c: lances.append(c))
    p = asyncio.run(re_.preparer(re_.DemandeAPreparer(mode="objectif", texte=EXEMPLES["bug"])))
    assert "Conditions d'arrêt :" in p["texte"] and lances == []


def test_le_texte_prepare_atteint_le_flux_de_la_mission(monkeypatch):
    """Appliqué puis lancé : la mission le reçoit comme description (ce que
    décompose le planificateur). Titre = l'objectif, pas un intitulé. Le mode
    « objectif » n'existe plus au lancement (moteur autonome retiré)."""
    from backend.mission import routes as mission_routes
    from backend.runs import routes_executions as re_

    recu: dict = {}

    async def create_mission(corps):
        recu.update(corps)
        return {"mission_id": "m1", "nodes": []}

    monkeypatch.setattr(mission_routes, "create_mission", create_mission)
    monkeypatch.setattr(re_, "_projection", lambda cle: {"id": cle})
    prepare = asyncio.run(re_.preparer(re_.DemandeAPreparer(mode="mission", texte=EXEMPLES["site"])))["texte"]
    asyncio.run(re_.creer(re_.NouvelleExecution(mode="mission", texte=prepare)))
    assert recu["description"] == prepare
    assert recu["title"] == "Crée un site vitrine pour le club de tennis."
