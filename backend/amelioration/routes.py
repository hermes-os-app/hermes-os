"""Voir, installer et annuler ce que l'assistant propose de changer dans Hermes OS."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.amelioration import service

router = APIRouter(prefix="/ameliorations", tags=["ameliorations"])


def _essayer(f, *a: Any) -> dict[str, Any]:
    import subprocess

    try:
        return f(*a)
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        raise HTTPException(422, str(e)[:800]) from e


@router.get("")
def lister() -> dict[str, Any]:
    return {"ameliorations": [{k: v for k, v in a.items() if k != "journal"} for a in service.lister()]}


@router.post("")
def commencer(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.commencer, str(corps.get("titre") or ""))


@router.get("/copie/chercher")
def chercher(texte: str, dans: str = "") -> dict[str, Any]:
    return _essayer(service.chercher, texte, dans)


@router.get("/copie/lire")
def lire(fichier: str, ligne: int = 1) -> dict[str, Any]:
    return _essayer(service.lire_ici, fichier, ligne)


@router.post("/copie/ecrire")
def ecrire(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(lambda: service.ecrire_ici(str(corps.get("fichier") or ""), *(corps.get(k) for k in ("contenu", "ancien", "nouveau"))))


@router.get("/{ident}")
def voir(ident: str) -> dict[str, Any]:
    return _essayer(service.voir, ident)


@router.post("/{ident}/installer")
def installer(ident: str) -> dict[str, Any]:
    return _essayer(service.installer, ident)


@router.post("/{ident}/annuler")
def annuler(ident: str) -> dict[str, Any]:
    return _essayer(service.annuler, ident)


@router.post("/{ident}/abandonner")
def abandonner(ident: str) -> dict[str, Any]:
    return _essayer(service.abandonner, ident)


@router.post("/{ident}/annoncer")
def annoncer(ident: str) -> dict[str, Any]:
    """Appelée par `installation.py` une fois Hermes OS reparti : lui seul peut prévenir les écrans et le téléphone."""
    from backend.core.event_hub import get_event_hub

    a = _essayer(service.lire, ident)
    get_event_hub().publish(service.AMELIORATION_EVENTS["finie"], {"id": ident, "titre": a.get("titre"), "etat": a.get("etat"), "raison": a.get("raison")})
    return {"annonce": True}
