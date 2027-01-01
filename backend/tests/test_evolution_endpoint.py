"""`GET /evolution/progression`, sur un état construit par le vrai pipeline.

Jusqu'au §9.2 (2026-09-28), ces tests construisaient leur état par
`PATCH /tasks/{id}` et `POST /evolution/process/{id}` — deux routes sans
appelant, retirées. Le pipeline reste servi à Hermes Agent par MCP
(`tasks_update`, `evolution_process_task`) et testé en direct dans
`test_self_evolution.py` ; ici on le déroule par les mêmes agents que la
route lit, puis on interroge la route qui reste.
"""
from __future__ import annotations

from backend.self_evolution.pipeline import process_task


def _terminer(client, titre: str, statut: str, project_id: str | None = None) -> None:
    from backend.api.routes import evolution as routes_evolution

    registre = routes_evolution.get_agent_registry()
    corps = {"title": titre, **({"project_id": project_id} if project_id else {})}
    tache = client.post("/tasks", json=corps).json()
    kronos = registre.get("kronos")
    kronos.update_task(tache["id"], status=statut)
    process_task(kronos.get_task(tache["id"]), registre.get("echo"))


def test_progression_reflects_task_and_skill_state(client):
    _terminer(client, "a", "done")
    _terminer(client, "b", "cancelled")

    response = client.get("/evolution/progression")
    assert response.status_code == 200
    body = response.json()
    assert body["tasks_terminal"] == 2
    assert body["tasks_succeeded"] == 1
    assert body["success_rate"] == 0.5
    assert body["skills_total"] == 1


def test_progression_scoped_to_project(client):
    _terminer(client, "a", "done", project_id="proj-1")
    _terminer(client, "b", "done", project_id="proj-2")

    response = client.get("/evolution/progression", params={"project_id": "proj-1"})
    body = response.json()
    assert body["tasks_terminal"] == 1
    assert body["skills_total"] == 1
