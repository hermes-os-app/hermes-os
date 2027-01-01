"""Routes du centre de mises à jour (2026-10-16). Voir `centre.py`."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.maj import centre

router = APIRouter(prefix="/maj", tags=["mises-a-jour"])


@router.get("")
async def etat() -> dict[str, Any]:
    return await asyncio.to_thread(centre.vue)


@router.post("/verifier")
async def verifier() -> dict[str, Any]:
    """Interroge les sources maintenant (git fetch, releases) : quelques
    secondes, rien n'est modifié."""
    await asyncio.to_thread(centre.verifier)
    return await asyncio.to_thread(centre.vue)


@router.post("/appliquer")
async def appliquer(corps: dict = Body(...)) -> dict[str, Any]:
    ids = corps.get("composants")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise HTTPException(422, "« composants » : une liste d'identifiants")
    try:
        # Appelé sur la boucle : `lancer` retient la boucle du backend pour
        # y arrêter llama-server plus tard, depuis le fil de la mise à jour.
        centre.lancer(ids)
    except centre.MajRefusee as exc:
        raise HTTPException(409, str(exc)) from exc
    return await asyncio.to_thread(centre.vue)


@router.post("/canal")
async def changer_canal(corps: dict = Body(...)) -> dict[str, Any]:
    """Installation par le `.exe` : « stable » ou « essai », puis une recherche sur le canal choisi."""
    from backend.maj import exe

    try:
        exe.choisir_canal(str(corps.get("canal")))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    await asyncio.to_thread(centre.verifier)
    return await asyncio.to_thread(centre.vue)


def _publication() -> Any:
    """Le bouton caché ne suffit pas : l'adresse elle-même n'existe que chez l'auteur."""
    try:
        from backend.maj import publication
    except ImportError:
        raise HTTPException(404, "Not Found") from None
    if not publication.est_l_auteur():
        raise HTTPException(404, "Not Found")
    return publication


@router.get("/publication")
async def apercu_publication() -> dict[str, Any]:
    return await asyncio.to_thread(_publication().apercu)


@router.post("/publication")
async def publier() -> dict[str, Any]:
    p = _publication()
    try:
        await asyncio.to_thread(p.lancer)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return await asyncio.to_thread(p.apercu)


@router.post("/llamacpp/revenir")
async def revenir_llamacpp() -> dict[str, Any]:
    try:
        message = await asyncio.to_thread(centre.revenir_llamacpp)
    except centre.MajRefusee as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"message": message, **(await asyncio.to_thread(centre.vue))}


@router.post("/strata/revenir")
async def revenir_strata() -> dict[str, Any]:
    try:
        message = await asyncio.to_thread(centre.revenir_strata)
    except centre.MajRefusee as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"message": message, **(await asyncio.to_thread(centre.vue))}
