"""Les tests du workspace tournent sous le nom du projet (incident 2026-10-21).

Premier travail Factory réel : `tests.ran: false`, raison « outside
ALLOWED_PATHS … A validated project grants its root only to actions that
name it (A-4) », alors que les quatre tests pytest du livrable passaient à
la main. `_verdict_des_tests` n'envoyait pas le `project_id` : tout projet
hors liste blanche voyait ses tests refusés, la qualité ne pouvait jamais
être `verifiee`, et chaque travail Factory escaladait ou se réparait pour
rien.
"""
from types import SimpleNamespace

from backend.mission import verification


def test_le_runner_recoit_le_projet_de_la_mission(tmp_path, monkeypatch):
    (tmp_path / "test_x.py").write_text("def test_x():\n    assert True\n")
    vus = {}

    def faux_run(aegis, repo, nom, **kw):
        vus.update(repo=repo, nom=nom, **kw)
        return SimpleNamespace(ran=True, runner=nom, passed=True, exit_code=0, reason="", output="")

    import backend.tools.verification as runners
    monkeypatch.setattr(runners, "run", faux_run)
    monkeypatch.setattr("backend.core.agent_registry.get_agent_registry",
                        lambda: SimpleNamespace(get=lambda _n: object()))

    r = verification._verdict_des_tests(str(tmp_path), True, "proj-42")

    assert vus["project_id"] == "proj-42"
    assert r["ran"] is True and r["passed"] is True


def test_verify_lit_le_projet_dans_le_contexte_de_la_mission(tmp_path, monkeypatch):
    """Le câblage, pas seulement le paramètre : le premier correctif lisait
    `mission.project_id`, attribut qui n'existe pas (le projet est dans
    `mission.context.project_id`) — les tests restaient refusés."""
    vus = {}

    def faux_tests(workspace, reported_success, project_id=None):
        vus["project_id"] = project_id
        return None

    monkeypatch.setattr(verification, "_verdict_des_tests", faux_tests)
    mission = SimpleNamespace(context=SimpleNamespace(project_id="proj-42"), nodes=[])
    avant = verification.snapshot(str(tmp_path))
    (tmp_path / "a.py").write_text("x = 1\n")
    apres = verification.snapshot(str(tmp_path))
    verification.verify("m1", True, str(tmp_path), avant, apres, mission=mission)
    assert vus["project_id"] == "proj-42"
