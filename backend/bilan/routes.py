"""Le bilan de la semaine et le relevé des écrans ouverts (audit E10)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from backend.bilan import semaine

router = APIRouter(prefix="/bilan", tags=["bilan"])


@router.get("/semaine")
def lire() -> dict[str, Any]:
    return semaine.bilan()


@router.post("/ecran")
def ecran_ouvert(corps: dict[str, Any] = Body(...)) -> dict[str, bool]:
    semaine.noter(str(corps.get("ecran") or ""))
    return {"success": True}
