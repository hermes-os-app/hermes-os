"""Les applications de la machine, appelées par l'outil `cockpit_do` du chat (`mcp_server/cockpit.py`)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.applications import bureau, navigateur, service, mini

router = APIRouter(prefix="/applications", tags=["applications"])


def _essayer(f, *a: Any, **k: Any) -> dict[str, Any]:
    try:
        return f(*a, **k)
    except (service.ApplicationRefusee, bureau.ContenuInvalide, OSError) as e:
        raise HTTPException(422, str(e)[:500]) from e


# `def` et non `async def` partout : un rendu Blender se fait attendre, la boucle de Hermes OS ne doit pas l'attendre avec lui.


@router.get("")
def lister(cherche: str = "") -> dict[str, Any]:
    return {"applications": service.lister(cherche)}


@router.post("/ouvrir")
def ouvrir(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.ouvrir, str(corps.get("application") or ""), str(corps.get("fichier") or ""))


@router.post("/blender")
def blender(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.blender, str(corps.get("script") or ""), str(corps.get("fichier") or ""), str(corps.get("titre") or "")[:120])


@router.post("/convertir")
def convertir(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.convertir, str(corps.get("fichier") or ""), str(corps.get("format") or ""))


@router.post("/document")
def document(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.creer_document, str(corps.get("contenu") or ""), str(corps.get("format") or ""), str(corps.get("titre") or ""))


@router.post("/montage")
def montage(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(service.rendre_montage, str(corps.get("fichier") or ""))


@router.post("/regarder")
async def regarder(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Une question sur une vidéo : une planche d'images horodatées, lue par le modèle de vision."""
    from backend.applications import regard_video

    try:
        return await regard_video.regarder(str(corps.get("fichier") or ""), str(corps.get("question") or ""))
    except service.ApplicationRefusee as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/travaux/{ident}")
def suivre(ident: str) -> dict[str, Any]:
    return _essayer(service.suivre, ident)


@router.get("/sorties/{ident}/{nom}")
def sortie(ident: str, nom: str):
    """Ce qu'une application vient de rendre. Une image ou une vidéo s'affiche ; le reste se télécharge, jamais exécuté dans la page."""
    from fastapi.responses import FileResponse

    f = _essayer(service.sortie, ident, nom)
    affichable = f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".mp4")
    return FileResponse(f, filename=f.name, content_disposition_type="inline" if affichable else "attachment",
                        headers={"X-Content-Type-Options": "nosniff"})


@router.get("/navigateur")
def lire_navigateur() -> dict[str, Any]:
    return navigateur.lire()


@router.put("/navigateur")
def regler_navigateur(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return navigateur.regler(visible=corps.get("visible"), garder=corps.get("garder"))


@router.post("/navigateur/ouvrir")
def ouvrir_navigateur() -> dict[str, Any]:
    return _essayer(navigateur.ouvrir)


@router.post("/mini")
def deposer_une_mini(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _essayer(mini.deposer, str(corps.get("titre") or ""), str(corps.get("html") or ""))


@router.get("/mini")
def lister_les_minis() -> dict[str, Any]:
    return {"pages": mini.lister()}


@router.delete("/mini/{ident}")
def retirer_une_mini(ident: str) -> dict[str, Any]:
    return _essayer(mini.retirer, ident)


@router.get("/mini/{ident}")
def lire_une_mini(ident: str) -> dict[str, Any]:
    return _essayer(mini.lire, ident)
