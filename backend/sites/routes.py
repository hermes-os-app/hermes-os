"""Les sites en ligne et leurs gestes (audit E9)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.sites import mise_en_ligne as m

router = APIRouter(prefix="/sites", tags=["sites"])


def _workspace(travail: str) -> str:
    from backend.factory.routes import _lire

    return str(_lire(travail)["workspace"])


@router.get("")
def lister() -> dict[str, Any]:
    return {"sites": m.lister()}


@router.get("/examen/{travail}")
def examiner(travail: str) -> dict[str, Any]:
    """Avant de demander : ce qui partirait. `possible` faux dit pourquoi, sans erreur : c'est une réponse, pas une panne."""
    try:
        e = m.examiner(_workspace(travail))
    except m.MiseEnLigneRefusee as exc:
        return {"possible": False, "raison": str(exc)}
    return {"possible": not e["bloquants"], **{k: e[k] for k in ("fichiers", "octets", "bloquants", "alertes")}}


@router.post("")
def publier(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Premier appel : `accord`, la demande est chez Aegis. Le même appel après l'accord met en ligne."""
    travail = str(corps.get("travail") or "")
    try:
        r = m.publier(_workspace(travail), str(corps.get("nom") or ""), str(corps.get("portee") or ""), travail=travail)
    except m.MiseEnLigneRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return {**r, "sites": m.lister()}


@router.post("/{site}/version")
def revenir(site: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        m.revenir(site, str(corps.get("version") or ""))
    except m.MiseEnLigneRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return lister()


@router.delete("/{site}")
def retirer(site: str) -> dict[str, Any]:
    try:
        m.retirer(site)
    except m.MiseEnLigneRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return lister()
