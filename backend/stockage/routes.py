"""L'assistant de stockage à l'écran (audit C8)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.stockage import gestes, inventaire

router = APIRouter(prefix="/stockage", tags=["stockage"])


@router.get("")
def lire() -> dict[str, Any]:
    return gestes.vue()


@router.post("/releve")
def relever() -> dict[str, Any]:
    inventaire.relever_en_fond()
    return gestes.vue()


@router.post("/gestes")
def demander(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        r = gestes.demander(str(corps.get("chemin") or ""), str(corps.get("geste") or ""),
                            str(corps.get("confirmation") or ""), str(corps.get("point") or ""))
    except gestes.GesteRefuse as exc:
        raise HTTPException(409, str(exc)) from exc
    return {**r, "vue": gestes.vue()}
