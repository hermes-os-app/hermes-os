"""Le délai d'un rôle qui n'écrit pas se compte en génération, sous le plafond mural de l'opérateur.

m11 du 2026-11-12 : SPEC_WRITER, sans un mot du projet dans le workspace, s'est documenté dans la base de connaissances
(25 recherches, fenêtre de 17 000 à 61 000 jetons) et a été coupé à 13 min sans rien rendre, dont 6 de lecture du
contexte. Le travail est resté BLOCKED avant que le constructeur ne soit appelé.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from types import SimpleNamespace

import pytest

from backend.factory import execution
from backend.runtime import relais_agent


def _role(rid="SPEC_WRITER", ecrit=False, revue=False):
    return SimpleNamespace(id=rid, ecrit=ecrit, revue=revue)


def _demande(role, **kw):
    return SimpleNamespace(role=role, workspace="", travail_id="fact_g", projet_id="p", par_tache=False,
                           portee_session="fact_g:CADRAGE", taches=[], delai_s=0, **kw)


def _generation(ms: float, cle="travail:fact_g:CADRAGE"):
    with relais_agent._verrou:
        relais_agent._appels.setdefault(cle, deque(maxlen=256)).append({"t": time.monotonic(), "generation_ms": ms})


@pytest.fixture
def banc(monkeypatch):
    from backend.mission import routes as mission_routes

    arretees = []

    async def pause(mid):
        arretees.append(mid)

    relais_agent.reset_pour_tests()
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    monkeypatch.setattr(execution, "_carte_prise_ailleurs", lambda: False)
    yield mission_routes, monkeypatch, arretees
    relais_agent.reset_pour_tests()


def _lancer(d, delai):
    return asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", delai))


def test_un_cadrage_qui_lit_longtemps_mais_genere_peu_n_est_pas_coupe_a_son_delai(banc):
    mission_routes, monkeypatch, arretees = banc

    async def se_documente(mid, detache=False):
        _generation(200.0)
        await asyncio.sleep(1.5)  # lecture du contexte et outils : pas de génération
        _generation(200.0)
        return {"ok": True}

    monkeypatch.setattr(mission_routes, "start_mission", se_documente)
    monkeypatch.setattr(execution, "DELAI_ROLE_S", 30)
    lance, arret = _lancer(_demande(_role()), 1)
    assert arret is None and lance == {"ok": True} and not arretees


def test_un_cadrage_qui_genere_au_dela_de_son_delai_est_coupe(banc):
    mission_routes, monkeypatch, arretees = banc

    async def bavarde(mid, detache=False):
        _generation(1500.0)
        await asyncio.sleep(30)

    monkeypatch.setattr(mission_routes, "start_mission", bavarde)
    monkeypatch.setattr(execution, "DELAI_ROLE_S", 30)
    debut = time.monotonic()
    _, arret = _lancer(_demande(_role()), 1)
    assert arret is not None and "délai dépassé" in arret.erreur and time.monotonic() - debut < 5


def test_le_plafond_mural_de_l_operateur_borne_toujours_le_cadrage(banc):
    mission_routes, monkeypatch, arretees = banc

    async def lit_sans_fin(mid, detache=False):
        _generation(10.0)
        await asyncio.sleep(30)

    monkeypatch.setattr(mission_routes, "start_mission", lit_sans_fin)
    monkeypatch.setattr(execution, "DELAI_ROLE_S", 2)
    debut = time.monotonic()
    _, arret = _lancer(_demande(_role()), 1)
    assert arret is not None and 1.9 <= time.monotonic() - debut < 5


def test_sans_mesure_de_generation_l_horloge_murale_reste_le_juge(banc):
    mission_routes, monkeypatch, arretees = banc

    async def muet(mid, detache=False):
        await asyncio.sleep(30)

    monkeypatch.setattr(mission_routes, "start_mission", muet)
    monkeypatch.setattr(execution, "DELAI_ROLE_S", 30)
    debut = time.monotonic()
    _, arret = _lancer(_demande(_role()), 1)
    assert arret is not None and time.monotonic() - debut < 5


def test_seuls_les_roles_qui_n_ecrivent_pas_et_sans_delai_impose_comptent_en_generation():
    assert execution.plafond_mural(_demande(_role())) == execution.DELAI_ROLE_S
    assert execution.plafond_mural(_demande(_role("CODE_REVIEW", revue=True))) == execution.DELAI_REVUE_S
    assert execution.plafond_mural(_demande(_role("FACTORY_BUILDER", ecrit=True))) is None
    impose = _demande(_role())
    impose.delai_s = 600
    assert execution.plafond_mural(impose) is None


def test_la_generation_se_somme_sur_la_session_et_ses_sessions_par_tache_seulement():
    relais_agent.reset_pour_tests()
    try:
        depuis = time.monotonic()
        _generation(1000.0, "travail:fact_g:CADRAGE")
        _generation(500.0, "travail:fact_g:CADRAGE:t1")
        _generation(9000.0, "travail:fact_g:CADRAGEX")
        _generation(9000.0, "travail:fact_h:CADRAGE")
        assert relais_agent.generation_sous("fact_g:CADRAGE", depuis) == pytest.approx(1.5)
        assert relais_agent.generation_sous("fact_z", depuis) is None
    finally:
        relais_agent.reset_pour_tests()


def test_un_constructeur_qui_attend_ses_tests_n_est_plus_coupe_a_son_delai(banc):
    """Bancs du 2026-11-06 au 12 : trois constructeurs coupés à « n'a pas rendu en 30 min » ; l'attente des outils (tests,
    installations) comptait comme du travail. Il continue tant qu'il génère sous son délai, jusqu'au plafond mural."""
    mission_routes, monkeypatch, arretees = banc

    async def attend_ses_tests(mid, detache=False):
        _generation(200.0)
        await asyncio.sleep(1.5)
        return {"ok": True}

    monkeypatch.setattr(mission_routes, "start_mission", attend_ses_tests)
    monkeypatch.setattr(execution, "PLAFOND_INCREMENT_S", 30)
    lance, arret = _lancer(_demande(_role("FACTORY_BUILDER", ecrit=True)), 1)
    assert arret is None and lance == {"ok": True} and not arretees


def test_le_plafond_mural_borne_toujours_le_constructeur(banc):
    mission_routes, monkeypatch, arretees = banc

    async def sans_fin(mid, detache=False):
        _generation(10.0)
        await asyncio.sleep(30)

    monkeypatch.setattr(mission_routes, "start_mission", sans_fin)
    monkeypatch.setattr(execution, "PLAFOND_INCREMENT_S", 2)
    debut = time.monotonic()
    _, arret = _lancer(_demande(_role("FACTORY_BUILDER", ecrit=True)), 1)
    assert arret is not None and "délai dépassé" in arret.erreur and 1.9 <= time.monotonic() - debut < 5
    assert execution.plafond_increment(_demande(_role("CODE_REVIEW", revue=True))) is None
