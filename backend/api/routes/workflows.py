"""Workflow endpoints — cahier des charges §15, §24.1 (GET /workflows,
POST /workflows, POST /workflows/{id}/run, POST /workflows/{id}/simulate).
Wraps backend/workflows/{schema,loader,engine}.py; GET/{id} and DELETE
are natural additions matching /tasks and /memory's CRUD shape, not
explicitly named in §24.1 but consistent with it.

Nodes/edges travel as plain dicts, not typed Pydantic sub-models: the
spec's edge contract uses "from", which isn't a valid Python field name
(same reasoning as messages.py) — WorkflowDefinition.from_dict()/
to_dict() already do this conversion, so routes just pass dicts through.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.workflows import loader
from backend.workflows.schema import InvalidWorkflowError, WorkflowDefinition

router = APIRouter()




class WorkflowCreateRequest(BaseModel):
    id: str
    name: str
    description: str = ""
    nodes: list[dict]
    edges: list[dict] = []
    project_id: str | None = None








@router.get("/workflows")
async def list_workflows(project_id: str | None = None) -> list[dict]:
    return [w.to_dict() for w in loader.list_workflows(project_id=project_id)]


@router.post("/workflows")
async def create_workflow(request: WorkflowCreateRequest) -> dict:
    try:
        workflow = WorkflowDefinition.from_dict(request.model_dump())
    except InvalidWorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    loader.save_workflow(workflow)
    return workflow.to_dict()










