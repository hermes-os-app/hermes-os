"""Routes du planificateur de missions (HOS-042).

Seule la liste des modèles reste exposée : le cockpit crée une mission par
`POST /missions`, qui planifie et construit le graphe en un appel. Les routes
`/planner/plan*` et `/planner/results*` sont parties le 2026-11-13 (dette
d'orphelins) : aucun appelant, et une planification hors mission n'a pas de
place quand Hermes Agent est le cerveau des missions.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter

from backend.mission.planner.mission_planner import MissionPlanner

router = APIRouter(prefix="/planner", tags=["planner"])

_planner: Optional[MissionPlanner] = None


def create_planner_routes(planner: MissionPlanner) -> APIRouter:
    global _planner
    _planner = planner
    return router


def _ensure_planner():
    if _planner is None:
        from fastapi import HTTPException
        raise HTTPException(503, "Planner not initialized")


@router.get("/templates")
async def list_templates():
    """List available mission templates."""
    _ensure_planner()
    return {"templates": _planner.list_templates(), "total": len(_planner.list_templates())}
