"""« Ce que Hermes a appris » à l'écran."""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException

from backend.progres import battements, cycle, echecs, repetitions

router = APIRouter(prefix="/progres", tags=["progres"])


def _essayer(f: Callable[..., Any], *a: Any, **k: Any) -> Any:
    try:
        return f(*a, **k)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except (ValueError, OSError) as e:
        raise HTTPException(422, str(e)[:500]) from e


@router.get("")
def voir() -> dict[str, Any]:
    from backend.amelioration import service
    from backend.conversation import corrections

    a = service.courante()
    return {"echecs": echecs.carnet(), "pannes": battements.pannes(), "automatisations": repetitions.lister(), "autonomie": cycle.etat(),
            "consignes": corrections.lister(),
            "correction": {k: a.get(k) for k in ("id", "titre", "etat", "etape", "prouvee", "explication", "raison")} if a else None}


@router.post("/echecs/{ident}")
def ranger_un_echec(ident: str, etat: str = Body(..., embed=True)) -> dict[str, Any]:
    if etat not in ("ouverte", "ignoree", "corrige"):
        raise HTTPException(422, "état inconnu")
    return _essayer(echecs.noter, ident, etat)


@router.post("/echecs/{ident}/corriger")
async def corriger_un_echec(ident: str) -> dict[str, Any]:
    try:
        return await cycle.corriger(ident)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)[:500]) from e


@router.patch("/automatisations/{ident}")
def modifier(ident: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(repetitions.modifier, ident, consigne=str(corps.get("consigne") or ""), heure=str(corps.get("heure") or ""), jours=corps.get("jours"))


@router.post("/automatisations/{ident}")
def repondre(ident: str, reponse: str = Body(..., embed=True)) -> dict[str, Any]:
    return _essayer(repetitions.arreter, ident) if reponse == "arreter" else _essayer(repetitions.repondre, ident, reponse)


@router.post("/domaines/{domaine}")
def basculer(domaine: str, actif: bool = Body(..., embed=True)) -> dict[str, Any]:
    return _essayer(cycle.basculer, domaine, actif)


@router.post("/reprendre")
def reprendre() -> dict[str, Any]:
    return cycle.reprendre()


@router.post("/journal/{ident}/annuler")
def annuler(ident: str) -> dict[str, Any]:
    return _essayer(cycle.annuler, ident)
