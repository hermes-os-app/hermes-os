"""H1 (Factory v4) : pause et rapport d'étape à 2 × la durée estimée, au plus tard à 4 h.

Incident empêché : un travail qui tourne des heures sans rendre compte (m4 de nuit, 4 h 19 d'acceptation après son délai le
2026-11-13) ; l'opérateur ne le découvrait qu'au matin. Ici, il s'arrête entre deux étapes, dit où il en est, et repart
d'une fenêtre neuve à la reprise.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from backend.factory import delais
from backend.factory.etats import Etat
from backend.tests.test_software_factory import FauxExecuteur, _orch, _travail, store  # noqa: F401


@pytest.fixture(autouse=True)
def _constructeur(monkeypatch):
    monkeypatch.setattr(delais, "_constructeur_actuel", lambda: "constructeur-actuel")


def _termine(store, tmp_path, duree_s, titre="Script de conversion", demande="Écris un script Python qui convertit un CSV", *,
             modele="constructeur-actuel", attente_s=0.0, options=None):
    t = _travail(store, tmp_path, titre=titre, demande=demande)
    for e in (Etat.TRIAGED, Etat.SPECIFIED, Etat.PLANNED, Etat.BUILDING, Etat.VERIFYING, Etat.REVIEWING,
              Etat.AUDITING, Etat.COMPLETED):
        store.transitionner(t["id"], e, raison="test")
    from sqlalchemy import update

    from backend.factory.store import FactoryExecutionRoleRow, FactoryTravailRow

    e = store.ouvrir_execution(t["id"], cycle=1, role="FACTORY_BUILDER")
    with store._sf() as s:
        s.execute(update(FactoryTravailRow).where(FactoryTravailRow.id == t["id"]).values(
            cree_le=1000.0, fini_le=1000.0 + duree_s + attente_s, changements_json=json.dumps({"options": options or {}})))
        s.execute(update(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.id == e["id"]).values(
            debut=1000.0, fin=1000.0 + duree_s, modele=modele, statut="termine"))
        s.commit()
    return t


def test_l_estimation_est_la_mediane_des_comparables_reussis_et_rien_sans_deux(store, tmp_path):
    neuf = _travail(store, tmp_path, titre="Script de conversion", demande="Écris un script Python qui convertit un CSV")
    assert delais.estimer(store, neuf) is None
    _termine(store, tmp_path, 1200)
    assert delais.estimer(store, neuf) is None  # un seul : une anecdote
    _termine(store, tmp_path, 3000)
    assert delais.estimer(store, neuf) == 2100.0
    assert delais.seuil(2100.0) == 4200.0 and delais.seuil(None) == delais.PLAFOND_S
    assert delais.seuil(3 * 3600) == delais.PLAFOND_S  # 4 h au plus tard


def test_ni_l_attente_d_un_accord_ni_un_ancien_modele_ne_comptent(store, tmp_path):
    """m4 du 2026-11-16 : 133 min entre la création et la fin, dont 39 de travail ; et tous les comparables dataient des modèles retirés."""
    neuf = _travail(store, tmp_path, titre="Script de conversion", demande="Écris un script Python qui convertit un CSV")
    _termine(store, tmp_path, 1200, attente_s=50_000)
    _termine(store, tmp_path, 9000, modele="gyro-retire")
    _termine(store, tmp_path, 60, options={"court": True})
    assert delais.estimer(store, neuf) is None
    _termine(store, tmp_path, 1400)
    assert delais.estimer(store, neuf) == 1300.0


def test_au_dela_de_la_fenetre_le_travail_s_arrete_avec_son_rapport(store, tmp_path):
    t = _travail(store, tmp_path)
    store.mettre_a_jour(t["id"], changements={"h1": {"estimation_s": 600.0, "seuil_s": 1200.0, "depart": time.time() - 1500}})
    fin = asyncio.run(_orch(store, FauxExecuteur({})).derouler(t["id"]))
    assert fin["statut"] == "PAUSED"
    assert fin["raison_blocage"] == "rapport_etape" or store.transitions(t["id"])[-1]["raison"] == "rapport_etape"
    rapport = fin["changements"]["rapport_etape"]
    assert rapport.startswith("Rapport d'étape : 25 min de travail pour une estimation de 10 min")
    assert fin["changements"]["h1"]["depart"] is None  # la fenêtre repart à la reprise, la pause ne compte pas


def test_dans_la_fenetre_rien_ne_s_arrete(store, tmp_path):
    h1 = {"estimation_s": None, "seuil_s": delais.PLAFOND_S, "depart": time.time() - 60}
    assert delais.depasse(h1) is False
    assert delais.depasse({**h1, "depart": None}) is False


def test_le_temps_passe_bloque_ne_compte_pas_comme_du_travail(store, tmp_path):
    """2026-12-23 : un travail bloqué 3 h faute de place sur la carte, puis débloqué, se mettait en pause aussitôt."""
    t = _travail(store, tmp_path)
    for e in (Etat.TRIAGED, Etat.BLOCKED):
        store.transitionner(t["id"], e, raison="ressource")
    store.mettre_a_jour(t["id"], changements={"garde": 1, "h1": {"estimation_s": 600.0, "seuil_s": 1200.0, "depart": time.time() - 9000}})
    _orch(store, FauxExecuteur({})).debloquer(t["id"])
    ch = store.lire(t["id"])["changements"]
    assert ch["h1"] == {"estimation_s": 600.0, "seuil_s": 1200.0, "depart": None} and ch["garde"] == 1
