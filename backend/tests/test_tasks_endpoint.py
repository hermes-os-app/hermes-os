"""`POST /tasks` et `GET /tasks`, les deux routes de tâches qui restent.

`GET/PATCH/DELETE /tasks/{id}` ont été retirées au §9.2 (2026-09-28) :
aucun appelant — ni cockpit, ni script, ni plugin. Hermes Agent met ses
tâches à jour par MCP (`tasks_update`), testé avec `KronosAgent` dans
`test_kronos_agent.py` ; leurs tests de route sont partis avec elles.
"""
from __future__ import annotations


def test_create_and_list_task(client):
    created = client.post("/tasks", json={"title": "Refactor auth", "priority": "high", "agent": "atlas"})
    assert created.status_code == 200
    body = created.json()
    assert body["title"] == "Refactor auth"
    assert body["status"] == "todo"
    assert body["priority"] == "high"

    listed = client.get("/tasks").json()
    assert [t["id"] for t in listed] == [body["id"]]


def test_create_task_rejects_invalid_priority(client):
    response = client.post("/tasks", json={"title": "x", "priority": "urgentissime"})
    assert response.status_code == 400


def test_list_tasks_filters_by_status(client):
    from backend.api.routes import tasks as routes_taches

    client.post("/tasks", json={"title": "a"})
    b = client.post("/tasks", json={"title": "b"}).json()
    routes_taches.get_agent_registry().get("kronos").update_task(b["id"], status="blocked")

    todo = client.get("/tasks", params={"status": "todo"})
    blocked = client.get("/tasks", params={"status": "blocked"})
    assert [t["title"] for t in todo.json()] == ["a"]
    assert [t["title"] for t in blocked.json()] == ["b"]


def test_list_tasks_rejects_invalid_status_filter(client):
    response = client.get("/tasks", params={"status": "not_real"})
    assert response.status_code == 400


def test_create_and_filter_task_by_project_id(client):
    created = client.post("/tasks", json={"title": "a", "project_id": "proj-1"})
    assert created.json()["project_id"] == "proj-1"
    client.post("/tasks", json={"title": "b", "project_id": "proj-2"})

    response = client.get("/tasks", params={"project_id": "proj-1"})

    assert [t["title"] for t in response.json()] == ["a"]
