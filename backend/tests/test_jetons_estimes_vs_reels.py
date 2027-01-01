"""L'estimation à 4 caractères/jeton de `context_engineering` n'a jamais été
confrontée à ce que llama-server compte. Sans cette confrontation, le budget
du relais (35 % de la fenêtre du rôle) repose sur un chiffre dont on ignore
l'erreur.

Ce qu'on ne doit pas faire : comparer l'estimation d'un prompt au cumul d'un
tour (1,96 M de jetons d'entrée mesurés le 2026-10-29 sur une tâche : le
rapport dirait le nombre d'appels d'outils, pas l'erreur d'estimation).
"""
from __future__ import annotations

import types
import uuid

from backend.runs import jetons_estimes as je
from backend.runs.journal_execution import JournalExecution


def _appels(*entrees):
    return [{"entree": e} for e in entrees]


def test_seul_le_premier_appel_du_tour_est_compare_pas_le_cumul():
    e = je.echantillon(estime_relais=500, estime_prompt=1000,
                       appels=_appels(3000, 9000, 15000), tours_de_session=1)
    assert e["reel_premier_appel"] == 3000 and e["rapport"] == 3.0
    assert e["ecart"] == 2000 and e["session_neuve"] is True


def test_un_appel_hors_tour_n_est_pas_le_prompt_de_la_tache():
    appels = [{"entree": 80, "nature": "titre"}, {"entree": 2500}]
    e = je.echantillon(estime_relais=0, estime_prompt=1000, appels=appels,
                       tours_de_session=1)
    assert e["reel_premier_appel"] == 2500


def test_rien_de_compte_donne_aucun_echantillon_pas_un_zero():
    assert je.echantillon(estime_relais=1, estime_prompt=10, appels=[],
                          tours_de_session=1) is None
    assert je.echantillon(estime_relais=1, estime_prompt=0,
                          appels=_appels(5), tours_de_session=1) is None


def test_agregat_par_modele_et_sessions_non_neuves_exclues():
    def ech(rapport, neuve=True):
        return {"rapport": rapport, "ecart": 100, "estime_relais": 10,
                "session_neuve": neuve}
    r = je.agreger([("a", ech(2.0)), ("a", ech(4.0)), ("a", ech(30.0, neuve=False)),
                    ("b", ech(1.5))])
    a = r["modeles"]["a"]
    assert a["echantillons"] == 2 and a["exclus_session_non_neuve"] == 1
    assert a["rapport_reel_sur_estime"] == {"mediane": 3.0, "min": 2.0, "max": 4.0}
    assert r["modeles"]["b"]["echantillons"] == 1


def test_sous_vingt_echantillons_le_rapport_dit_que_c_est_trop_mince():
    r = je.agreger([("a", {"rapport": 2.0, "session_neuve": True})] * 19
                   + [("b", {"rapport": 2.0, "session_neuve": True})] * 20)
    assert r["modeles"]["a"]["assez_pour_corriger"] is False
    assert r["modeles"]["b"]["assez_pour_corriger"] is True


def test_le_tour_d_agent_pose_l_echantillon_seulement_s_il_y_a_mesure():
    from backend.execution.task_executor import RealTaskExecutor

    assert RealTaskExecutor._jetons_estimes(10, 100, [], 1) == {}
    pose = RealTaskExecutor._jetons_estimes(10, 100, _appels(250), 1)
    assert pose[je.CLE]["rapport"] == 2.5 and pose[je.CLE]["estime_relais"] == 10


def test_l_estimation_du_relais_est_gardee_pour_le_tour_et_ne_leve_jamais():
    from backend.execution.task_executor import RealTaskExecutor

    ex = RealTaskExecutor.__new__(RealTaskExecutor)  # sans __init__ : ne doit pas lever
    ex._noter_estimation_relais(types.SimpleNamespace(task_id="t1"), "x" * 400)
    assert ex._estimation_relais == {"t1": 100}


def test_le_routage_publie_l_echantillon_et_le_journal_le_relit():
    from backend.execution.mission_executor import MissionExecutor

    vus = []
    moteur = types.SimpleNamespace(
        _publish=lambda t, p, **k: vus.append((t, p)), _runs={})
    sm = types.SimpleNamespace(_meta=types.SimpleNamespace(
        mission_id="m", execution_id="x"))
    task = types.SimpleNamespace(task_id="t", title="", retries=0,
                                 decision_de_routage="{}")
    outcome = types.SimpleNamespace(model="m-test", runtime_id="hermes-agent",
                                    duration_ms=1000.0, prompt_tokens=7,
                                    completion_tokens=3)
    echantillon = {"rapport": 2.5, "ecart": 150, "estime_relais": 40,
                   "estime_prompt": 100, "reel_premier_appel": 250,
                   "session_neuve": True}
    MissionExecutor._publier_le_routage(
        moteur, sm, task, outcome, {je.CLE: echantillon, "token_counts": "reported"})
    payload = next(p for t, p in vus if t == "execution.routage")
    assert payload[je.CLE] == echantillon

    mission = f"m-{uuid.uuid4().hex[:8]}"
    journal = JournalExecution()
    journal.consigner("execution.routage", {**payload, "mission_id": mission})
    agg = je.depuis_le_journal(journal.lire_type("execution.routage"))
    assert agg["modeles"]["m-test"]["echantillons"] >= 1


def test_la_route_est_declaree_avant_le_parametre_de_chemin():
    """Commit f15b306 : une route fixe placée après `/{cle}` est masquée."""
    from backend.runs.routes_executions import router

    chemins = [r.path for r in router.routes]
    assert chemins.index("/executions/jetons-estimes") < chemins.index("/executions/{cle}")
