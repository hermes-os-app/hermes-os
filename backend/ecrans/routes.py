"""Les captures et l'audit des écrans de Hermes OS (audit E11, E12)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from backend.ecrans import audit, capture

router = APIRouter(prefix="/ecrans", tags=["ecrans"])


@router.get("/audit")
def lire_audit() -> dict[str, Any]:
    return audit.vue()


@router.post("/audit")
def lancer_audit() -> dict[str, Any]:
    if not audit.lancer():
        raise HTTPException(409, "Un audit des écrans tourne déjà.")
    return audit.vue()


@router.post("/capture")
def capturer(corps: dict[str, Any] = Body(...)) -> FileResponse:
    try:
        f = capture.capturer(str(corps.get("ecran") or ""), str(corps.get("onglet") or ""), str(corps.get("taille") or "moyen"))
    except capture.EcranInconnu as exc:
        raise HTTPException(422, str(exc)) from exc
    return FileResponse(f, media_type="image/jpeg", filename=f.name)
