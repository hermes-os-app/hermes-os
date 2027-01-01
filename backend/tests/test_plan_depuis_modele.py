"""2026-09-27 : planifier depuis un modèle rendait toujours un plan invalide
(étapes manquantes), sans dépendances, et partageait les tâches du modèle."""
from backend.mission.planner.mission_planner import MissionPlanner
from backend.mission.planner.planner_models import PlanningRequest


def _plan(planner, tid="api_service"):
    return planner.plan_from_template(tid, PlanningRequest(user_request="API de test", objective="test"))


def test_un_plan_tire_d_un_modele_est_valide_et_sequentiel():
    planner = MissionPlanner()
    r = _plan(planner)
    assert r.validation.valid, r.errors
    ids = [t.task_id for t in r.task_breakdowns]
    for precedente, tache in zip(r.task_breakdowns, r.task_breakdowns[1:]):
        assert tache.depends_on == [precedente.task_id]
    assert r.task_breakdowns[0].depends_on == []
    assert len(set(ids)) == len(ids)


def test_deux_plans_ne_partagent_ni_taches_ni_modele():
    planner = MissionPlanner()
    a, b = _plan(planner), _plan(planner)
    assert not {t.task_id for t in a.task_breakdowns} & {t.task_id for t in b.task_breakdowns}
    modele = planner._templates.get_template("api_service")
    assert all(t.depends_on == [] for t in modele.tasks)
