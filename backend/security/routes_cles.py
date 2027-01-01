"""`/cles` — les clés d'API, saisies depuis l'interface (§9.4, étape 2).

Écriture seule : aucune réponse ne contient de clé, pas même tronquée.
L'état dit « configurée » et le verdict du fournisseur, rien d'autre.

Ces routes passent par `GardeJeton` comme tout `/api/v1` : c'est l'étape 1
de §9.4, et la raison pour laquelle elle devait venir avant. Sans jeton,
une page web ouverte dans le navigateur de l'opérateur pouvait poster sa
propre clé à la place de la sienne — et recevoir ensuite chaque
conversation envoyée au cloud.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from backend.security import cles_api

router = APIRouter(prefix="/cles", tags=["cles"])


def _service(identifiant: str) -> str:
    try:
        return cles_api.service(identifiant).identifiant
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("")
async def lister() -> dict:
    return {"services": cles_api.etats(), "fichier": str(cles_api.chemin_env())}


@router.put("/{identifiant}")
async def enregistrer(identifiant: str, corps: dict = Body(...)) -> dict:
    """Pose la clé, puis la fait vérifier par le fournisseur.

    La vérification suit l'écriture plutôt que de la conditionner : un
    fournisseur injoignable ne doit pas empêcher de saisir une clé juste,
    et le verdict reste affiché à côté.
    """
    ident = _service(identifiant)
    try:
        cles_api.enregistrer(ident, str(corps.get("cle") or ""))
    except cles_api.CleRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return await cles_api.verifier(ident)


@router.post("/{identifiant}/verifier")
async def verifier(identifiant: str) -> dict:
    return await cles_api.verifier(_service(identifiant))


@router.delete("/{identifiant}")
async def retirer(identifiant: str) -> dict:
    ident = _service(identifiant)
    cles_api.retirer(ident)
    return cles_api.etat(ident)


@router.get("/modeles-cloud")
async def modeles_cloud() -> dict:
    """Ce que le sélecteur peut proposer : chaque service, ouvert ou non,
    et la raison quand il ne l'est pas — une clé absente et un plafond
    absent ne se ressemblent pas, et l'opérateur doit savoir lequel."""
    import asyncio

    from backend.ral import cloud_par_agent

    return {"services": await asyncio.to_thread(cloud_par_agent.catalogue)}
