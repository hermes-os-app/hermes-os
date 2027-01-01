"""Un tour d'agent annulé ne relance pas la tâche par un autre runtime.

Incident : Carnet (fact_964a5dc0666f, 2026-10-30). Le travail arrêté à 23:27:20 (`session/cancel`, « Cancelled session »
dans le journal de l'agent) recevait un nouveau prompt trois secondes plus tard : le tour annulé rendait « non abouti »,
`_par_le_harnais` rendait `None`, et `_chat` retombait sur `HermesAgentCliRuntime`. L'agent arrêté continuait d'écrire, et
sa mission gardait l'unique place d'exécution (« n'a pas obtenu de place en 1200 s »).
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


def _executeur(monkeypatch, tour):
    from backend.execution.task_executor import RealTaskExecutor
    import backend.ral.adapters.prerequis_harnais as pre
    import backend.ral.adapters.sessions_de_mission as sess

    from backend.tests.test_harnais_dans_les_missions import _RegistreFactice

    monkeypatch.setattr(pre, "verifier", lambda **_: SimpleNamespace(pret=True))
    monkeypatch.setattr(sess, "registre", lambda: _RegistreFactice(tour))
    return RealTaskExecutor(chat=lambda **_: None, harnais_actif=True)


def _tour(executeur, tmp_path):
    return asyncio.run(executeur._par_le_harnais(
        [{"role": "user", "content": "x"}], model="m",
        runtime_ctx={"mission_id": "m", "workspace": str(tmp_path), "task_id": "t"}, task=object()))


def test_un_tour_annule_arrete_la_tache_au_lieu_de_rendre_la_main_au_repli(tmp_path, monkeypatch):
    from backend.execution.task_executor import TourAnnuleError
    from backend.ral.adapters.sessions_de_mission import Tour

    executeur = _executeur(monkeypatch, Tour(texte="début de réponse", stop="cancelled"))
    try:
        with pytest.raises(TourAnnuleError):
            _tour(executeur, tmp_path)
    finally:
        executeur.close()


def test_un_tour_simplement_non_abouti_garde_son_repli(tmp_path, monkeypatch):
    from backend.ral.adapters.sessions_de_mission import Tour

    executeur = _executeur(monkeypatch, Tour(texte="", stop="end_turn"))
    try:
        assert _tour(executeur, tmp_path) is None
    finally:
        executeur.close()


def test_m5_un_role_perdu_sur_une_mission_en_pause_n_est_pas_repris(monkeypatch):
    """Banc du 2026-11-07 : la revue coupée à son délai était reprise sur sa mission en pause et gardait l'unique place 20 min."""
    from backend.execution import reglages_executeur
    from backend.mission import routes as mission_routes
    from backend.mission.mission_models import MissionStatus

    tache = SimpleNamespace(mission_id="m-pause")
    monkeypatch.setattr(mission_routes, "get_mission_by_id", lambda mid: SimpleNamespace(status=MissionStatus.PAUSED))
    assert reglages_executeur._mission_arretee(tache)
    monkeypatch.setattr(mission_routes, "get_mission_by_id", lambda mid: SimpleNamespace(status=MissionStatus.RUNNING))
    assert not reglages_executeur._mission_arretee(tache)
