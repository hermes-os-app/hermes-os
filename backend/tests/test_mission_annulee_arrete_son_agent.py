"""Annuler une mission arrête l'agent qui travaille pour elle.

Incident du 2026-12-30 : une mission annulée à 2 h 45 affichait `cancelled` pendant que son agent gardait la carte à 99 % et
le bail d'inférence. Tué à la main, il a été relancé aussitôt par le mode jetable ; il a fallu redémarrer le backend.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.execution import tours_de_mission as tdm


class _Registre:
    def __init__(self):
        self.ordres = []

    async def interrompre(self, cle):
        self.ordres.append(cle)
        return True


@pytest.fixture
def registre(monkeypatch):
    import backend.ral.adapters.sessions_de_mission as sess

    faux = _Registre()
    monkeypatch.setattr(sess, "registre", lambda: faux)
    monkeypatch.setattr(tdm, "_tours", [])
    return faux


def test_l_ordre_est_repete_jusqu_a_la_fin_du_tour(registre):
    """Une session met une minute à s'ouvrir : un seul ordre, parti trop tôt, se perdait."""
    async def scenario():
        with tdm.tour_de("m1", "projet:p"):
            arret = asyncio.create_task(tdm.interrompre("m1", periode_s=0.01, delai_s=5))
            while len(registre.ordres) < 3:
                await asyncio.sleep(0.005)
            assert not arret.done()
        return await arret

    assert asyncio.run(scenario()) is True
    assert set(registre.ordres) == {"projet:p"}


def test_une_mission_qui_attend_ne_coupe_pas_celle_qui_travaille(registre):
    """Deux missions d'un même projet partagent la session : la seconde, annulée dans la file, ne tient rien."""
    async def scenario():
        with tdm.tour_de("travaille", "projet:p"), tdm.tour_de("attend", "projet:p"):
            return await tdm.interrompre("attend", periode_s=0.01, delai_s=0.05)

    assert asyncio.run(scenario()) is False
    assert registre.ordres == []


def test_une_mission_sans_tour_n_envoie_rien(registre):
    assert asyncio.run(tdm.interrompre("m1", periode_s=0.01, delai_s=1)) is True
    assert registre.ordres == []


def test_la_route_d_annulation_arrete_l_agent(monkeypatch):
    from backend.mission import routes
    from backend.mission.mission_models import Mission, MissionStatus

    mission = Mission(title="t", objective="o")
    mission.status = MissionStatus.RUNNING
    arretees = []
    monkeypatch.setattr(routes, "_missions", {mission.mission_id: mission})
    monkeypatch.setattr(routes, "_executor", SimpleNamespace(
        cancel_mission=lambda m: setattr(m, "status", MissionStatus.CANCELLED)))
    monkeypatch.setattr(routes, "_record_episode", lambda m: None)
    monkeypatch.setattr(tdm, "interrompre_en_fond", arretees.append)

    asyncio.run(routes.cancel_mission(mission.mission_id))

    assert arretees == [mission.mission_id]


def test_une_mission_annulee_ne_commence_pas_de_tour(tmp_path, monkeypatch):
    from backend.execution.task_executor import TourAnnuleError
    from backend.mission import routes
    from backend.mission.mission_models import MissionStatus
    from backend.ral.adapters.sessions_de_mission import Tour
    from backend.tests.test_tour_annule_sans_repli import _executeur

    statut = SimpleNamespace(status=MissionStatus.CANCELLED)
    monkeypatch.setattr(routes, "get_mission_by_id", lambda mid: statut)
    executeur = _executeur(monkeypatch, Tour(texte="fait", stop="end_turn"))

    def tour():
        return asyncio.run(executeur._par_le_harnais(
            [{"role": "user", "content": "x"}], model="m",
            runtime_ctx={"mission_id": "m", "workspace": str(tmp_path), "task_id": "t"},
            task=SimpleNamespace(mission_id="m", task_id="t")))

    try:
        with pytest.raises(TourAnnuleError):
            tour()
        # En pause, la tâche engagée va au bout.
        statut.status = MissionStatus.PAUSED
        assert tour() is not None
    finally:
        executeur.close()
    assert tdm._tours == []


def test_un_agent_tue_sur_une_mission_annulee_n_est_pas_relance(tmp_path, monkeypatch):
    import backend.ral.adapters.hermes_agent_cli as cli
    from backend.execution.task_executor import RealTaskExecutor, TourAnnuleError
    from backend.mission import routes
    from backend.mission.mission_models import MissionStatus

    lances = []

    class _Jetable:
        def __init__(self, config):
            lances.append(config.model)

        async def start(self):
            raise RuntimeError("lancé")

    async def rien(*_, **__):
        return None

    statut = SimpleNamespace(status=MissionStatus.CANCELLED)
    monkeypatch.setattr(routes, "get_mission_by_id", lambda mid: statut)
    monkeypatch.setattr(cli, "HermesAgentCliRuntime", _Jetable)
    executeur = RealTaskExecutor(chat=lambda **_: None, harnais_actif=True)
    monkeypatch.setattr(executeur, "_modele_pour_l_agent", lambda m, *_: (m, None, None))
    monkeypatch.setattr(executeur, "_servir_pour_l_agent", rien)
    monkeypatch.setattr(executeur, "_par_le_harnais", rien)
    chat = executeur._hermes_agent_chat_for(SimpleNamespace(mission_id="m", task_id="t"), ("p", str(tmp_path)))
    try:
        with pytest.raises(TourAnnuleError):
            asyncio.run(chat(messages=[], model="m"))
        assert lances == []
        # Témoin : une mission vivante garde son secours.
        statut.status = MissionStatus.RUNNING
        with pytest.raises(RuntimeError, match="lancé"):
            asyncio.run(chat(messages=[], model="m"))
    finally:
        executeur.close()
