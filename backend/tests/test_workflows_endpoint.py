from __future__ import annotations

# `GET/DELETE /workflows/{id}`, `/run`, `/simulate` et `/workflows/runs/{id}`
# ont été retirées au §9.2 (2026-09-28) : aucun appelant. Le moteur qu'elles
# enveloppaient reste servi par MCP (`workflows_*`) et testé en direct
# (`test_workflow_engine.py`, `test_workflow_parallel.py`) ; il reste ici la
# liste et la création, que le cockpit utilise.

_WORKFLOW = {
    "id": "wf-1",
    "name": "Test Workflow",
    "nodes": [
        {"id": "create", "action": "tasks_create", "params": {"title": "hello"}},
        {"id": "list", "action": "tasks_list", "params": {}},
    ],
    "edges": [{"from": "create", "to": "list"}],
}


def test_list_workflows_empty_by_default(client):
    response = client.get("/workflows")

    assert response.status_code == 200
    assert response.json() == []


def test_create_workflow_persists_across_list(client):
    client.post("/workflows", json=_WORKFLOW)

    response = client.get("/workflows")

    assert [w["id"] for w in response.json()] == ["wf-1"]


def test_create_invalid_workflow_returns_400(client):
    bad = dict(_WORKFLOW, edges=[{"from": "create", "to": "ghost"}])

    response = client.post("/workflows", json=bad)

    assert response.status_code == 400


def test_create_workflow_with_project_id_and_filter_list(client):
    scoped = dict(_WORKFLOW, id="wf-scoped", project_id="proj-1")
    created = client.post("/workflows", json=scoped)
    assert created.json()["project_id"] == "proj-1"
    client.post("/workflows", json=dict(_WORKFLOW, id="wf-other", project_id="proj-2"))

    response = client.get("/workflows", params={"project_id": "proj-1"})

    assert [w["id"] for w in response.json()] == ["wf-scoped"]


