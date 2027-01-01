"""Les objectifs de l'ancien moteur autonome restent lisibles, sans pouvoir être repris.

Le moteur autonome est retiré (audit F13, 2026-12-23) : confier un but passe par la
Factory. Ses objectifs déjà enregistrés sont des exécutions passées, que la vue
d'exécution doit continuer à montrer — une exécution connue ne disparaît pas parce que
son moteur n'existe plus — mais qu'aucun bouton ne doit faire croire reprenables.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from backend.runs import archives_objectifs, projection
from backend.runs import routes_executions as routes
from backend.storage.database_manager import DatabaseConfig, DatabaseManager

CREE = "2026-10-01T10:00:00+00:00"


def _ecrire(archive, goal_id, statut, *, mission_id="", rapport=None):
    document = {"goal": {"goal_id": goal_id, "user_request": f"demande de {goal_id}",
                         "interpreted_goal": "but compris", "status": statut,
                         "domain": "code", "created_at": CREE,
                         "completed_at": CREE if statut == "completed" else None},
                "rapport": rapport}
    archive._db.execute(  # noqa: SLF001
        "INSERT INTO objectifs (goal_id, mission_id, statut, cree_le, maj_le, document) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (goal_id, mission_id, statut, CREE, CREE, json.dumps(document)))


@pytest.fixture
def archive(tmp_path):
    a = archives_objectifs.ArchiveObjectifs(
        DatabaseManager(DatabaseConfig(name=str(tmp_path / "hermes"))))
    archives_objectifs.remplacer(a)
    _ecrire(a, "g_fini", "completed", mission_id="m_fini",
            rapport={"execution_summary": "fait", "lessons": ["une leçon"],
                     "verification": {"verified": True, "measured": True,
                                      "tests": {"ran": True, "passed": True}}})
    _ecrire(a, "g_coupe", "executing")
    return a


def test_un_objectif_archive_se_projette_avec_sa_demande_et_son_rapport(archive):
    vue = projection.projeter("g_fini")

    assert vue["mode"] == "objectif" and vue["goal_id"] == "g_fini"
    assert vue["demande"] == "demande de g_fini"
    assert vue["interpretation"]["texte"] == "but compris"
    assert vue["phase"] == "terminee"
    assert vue["resultat"]["resume"] == "fait" and vue["resultat"]["lecons"] == ["une leçon"]
    assert vue["qualite"] == "verifiee"


def test_un_objectif_qui_n_a_pas_fini_est_dit_interrompu_pas_en_cours(archive):
    """Plus aucune marche ne le fait avancer : le montrer « en cours » mentirait."""
    vue = projection.projeter("g_coupe")

    assert vue["statut"] == "executing" and vue["phase"] == "interrompue" and not vue["vivant"]


def test_aucune_action_n_est_offerte_sur_un_objectif_archive(archive):
    assert projection.projeter("g_coupe")["actions"] == {
        "demarrer": False, "pause": False, "reprendre": False, "annuler": False}


def test_la_liste_montre_les_objectifs_archives(archive):
    lignes = {l["id"]: l for l in projection.lister(50)}

    assert lignes["g_fini"]["mode"] == "objectif" and lignes["g_fini"]["phase"] == "terminee"
    assert lignes["g_coupe"]["phase"] == "interrompue"


def test_la_mission_d_un_objectif_archive_retrouve_son_objectif(archive):
    from backend.runs.contexte_execution import objectif_de

    assert objectif_de("m_fini") == "g_fini"
    assert objectif_de("m_inconnue") == ""


@pytest.mark.parametrize("action", ["pause", "reprendre", "annuler"])
def test_un_objectif_archive_ne_se_pilote_plus(archive, action):
    with pytest.raises(HTTPException) as e:
        asyncio.run(getattr(routes, action)("g_coupe"))

    assert e.value.status_code == 409 and "lecture seule" in e.value.detail


def test_un_objectif_archive_se_retire_de_la_liste(archive):
    asyncio.run(routes.supprimer("g_fini"))

    assert projection.projeter("g_fini") is None
    assert archive.lire("g_fini") is None and archive.lire("g_coupe") is not None


def test_creer_un_objectif_renvoie_vers_la_factory():
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes.creer(routes.NouvelleExecution(mode="objectif", texte="Fais ceci.")))

    assert e.value.status_code == 422 and "Factory" in e.value.detail
