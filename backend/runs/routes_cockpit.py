"""`GET /cockpit/overview` — la situation que lit le Cockpit.

Lecture seule par contrat, comme `/operations` : aucune méthode autre que
`GET` ne vit sous ce préfixe. Une vue qui écrirait deviendrait un second
chemin vers l'état ; les actions restent sur leurs routes (`/executions`,
`/security/approvals`), derrière leurs portes.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

router = APIRouter(prefix="/cockpit", tags=["cockpit"])


@router.get("/overview")
def overview(recentes: int = Query(6, ge=0, le=20)) -> dict:
    from backend.runs.situation import situation

    return situation(recents=recentes)
