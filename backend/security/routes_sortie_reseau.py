"""`/securite/sortie-reseau` — la liste blanche du terminal isolé, son journal et son état.

Ajouter un domaine est un acte de l'opérateur : la liste est un canal de sortie
possible, elle reste courte. Toute écriture ici passe par l'API authentifiée
du backend ; l'agent n'a aucun outil qui l'atteigne.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/securite/sortie-reseau", tags=["securite"])


class Domaine(BaseModel):
    domaine: str = Field(min_length=3, max_length=253)


@router.get("")
async def lire() -> dict[str, Any]:
    from backend.runtime import proxy_sortie

    livree = proxy_sortie.liste_livree()
    return {"etat": await asyncio.to_thread(proxy_sortie.etat),
            "livres": livree["domaines"], "ajoutes": proxy_sortie.ajouts(),
            "ports": livree["ports"]}


@router.post("/domaines")
async def ajouter(corps: Domaine) -> dict[str, Any]:
    from backend.runtime import proxy_sortie

    try:
        return {"domaine": proxy_sortie.ajouter(corps.domaine)}
    except proxy_sortie.DomaineInvalide as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/domaines/{domaine}")
async def retirer(domaine: str) -> dict[str, Any]:
    from backend.runtime import proxy_sortie

    try:
        return {"domaine": domaine, "retire": proxy_sortie.retirer(domaine)}
    except proxy_sortie.DomaineInvalide as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/caches")
async def caches() -> dict[str, Any]:
    from backend.runtime import proxy_sortie

    return {"caches": await asyncio.to_thread(proxy_sortie.caches)}


@router.delete("/caches")
async def purger() -> dict[str, Any]:
    """Un cache utilisé par un terminal vivant n'est pas retiré (`restants`)."""
    from backend.runtime import proxy_sortie

    avant = [c["nom"] for c in await asyncio.to_thread(proxy_sortie.caches) if c["existe"]]
    retires = await asyncio.to_thread(proxy_sortie.purger_caches)
    return {"retires": [n for n in retires if n in avant],
            "restants": [n for n in avant if n not in retires]}


@router.get("/terminaux")
async def terminaux() -> dict[str, Any]:
    """Les terminaux Docker vivants : session, âge, mémoire réellement utilisée."""
    from backend.runtime import terminaux_docker

    return await asyncio.to_thread(terminaux_docker.etat_terminaux)


class PortAExposer(BaseModel):
    session: str = Field(min_length=1, max_length=128)
    port: int


@router.get("/ports")
async def ports() -> dict[str, Any]:
    """Les ports de terminal publiés sur le loopback de l'hôte."""
    from backend.runtime import ports_terminal

    return {"ports": await asyncio.to_thread(ports_terminal.lister)}


@router.post("/ports")
async def exposer_port(corps: PortAExposer) -> dict[str, Any]:
    """Publie un port du terminal d'une session sur 127.0.0.1 — acte de l'opérateur."""
    from backend.runtime import ports_terminal

    try:
        return await asyncio.to_thread(ports_terminal.exposer, corps.session, corps.port)
    except ports_terminal.PortRefuse as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/ports/{session}/{port}")
async def retirer_port(session: str, port: int) -> dict[str, Any]:
    from backend.runtime import ports_terminal

    return {"session": session, "port": port,
            "retire": await asyncio.to_thread(ports_terminal.retirer, session, port)}


@router.get("/journal")
async def journal(n: int = 100) -> dict[str, Any]:
    from backend.runtime import proxy_sortie

    return {"requetes": proxy_sortie.journal(n)}
