"""Un découpage manqué ne remplace plus la demande par un gabarit (2026-10-08).

L'incident : l'objectif « corriger Pong Android » voit son découpage expirer
(180 s, réponse arrivée à 202,8 s). Le repli prend le gabarit générique —
Analyze / Design / Implement / **Write tests** / Document. La tâche « Write
tests : Create comprehensive test suite » tombe sur un projet sans
infrastructure de test ; l'agent passe plus d'une heure à compiler du Kotlin
à la main, et aucune des trois corrections demandées n'est faite.
"""
from __future__ import annotations

import asyncio
import concurrent.futures

import pytest

from backend.mission.planner.planner_models import PlanningRequest, TaskCategory
from backend.mission.planner.task_decomposer import TaskDecomposer

DEMANDE_PONG = (
    "Corrige le Pong Android : un tap doit servir la balle, le message déborde "
    "de l'écran, la raquette de l'IA cache le score. Fais-le rapidement."
)


def test_sans_decoupage_la_demande_est_une_seule_tache_qui_la_porte():
    taches, methode = TaskDecomposer().decompose_with_method(
        PlanningRequest(user_request=DEMANDE_PONG, objective="Corriger Pong"))
    assert methode == "generic_fallback"  # toujours signalé comme plan générique
    travail, validation = taches
    assert DEMANDE_PONG in travail.description
    assert "Corriger Pong" in travail.description
    assert travail.category is TaskCategory.IMPLEMENTATION
    assert validation.title == "Validation finale"
    # Rien que la demande n'ait demandé.
    assert not any(t.category is TaskCategory.TESTING for t in taches)
    assert not any(t.category is TaskCategory.DOCUMENTATION for t in taches)


def test_un_motif_se_reconnait_au_mot_entier():
    """« rapidement » contient « api » : ce n'est pas une demande d'API."""
    _, methode = TaskDecomposer().decompose_with_method(
        PlanningRequest(user_request=DEMANDE_PONG))
    assert not methode.startswith("pattern:")


def test_un_motif_reconnu_garde_la_demande_dans_chaque_tache():
    demande = "Build the REST api for invoices, with pagination."
    taches, methode = TaskDecomposer().decompose_with_method(PlanningRequest(user_request=demande))
    assert methode == "pattern:api"
    assert all(demande in t.description for t in taches if t.title != "Validation finale")


def test_un_decoupage_expire_n_occupe_plus_le_modele():
    """La requête continuait 22 s après l'expiration, réponse jetée."""
    decoupeur = TaskDecomposer()
    arretee = []

    async def _longue():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            arretee.append(True)
            raise

    try:
        with pytest.raises(concurrent.futures.TimeoutError):
            decoupeur._run_coro(_longue(), timeout=0.05)
        # Le temps pour la boucle dédiée d'exécuter l'annulation.
        decoupeur._run_coro(asyncio.sleep(0.05), timeout=5)
        assert arretee == [True]
    finally:
        decoupeur.close()
