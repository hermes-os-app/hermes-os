"""Routes de la page « État de l'installation »."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException, Query

from backend.installation import carte, service
from backend.installation.commandes import SANS_FENETRE, InstallationEchouee

router = APIRouter(prefix="/installation", tags=["installation"])


async def _faire(geste: Callable[[], Any]) -> Any:
    try:
        return await asyncio.to_thread(geste)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    except (ValueError, InstallationEchouee) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("")
async def etat() -> dict[str, Any]:
    return await _faire(service.vue)


@router.post("/installer")
async def installer(corps: dict = Body(...)) -> dict[str, Any]:
    """`{"lot": "essentiel"}` ou `{"ids": [...], "conditions": [...]}`. Un élément déjà là est seulement réessayé."""
    lot, ids = str(corps.get("lot") or ""), [str(i) for i in corps.get("ids") or []]
    if not lot and not ids:
        raise HTTPException(422, "« lot » ou « ids »")
    if lot and lot not in service.registre.LOTS:
        raise HTTPException(422, f"lot inconnu : {lot}")
    return await _faire(lambda: service.demander(ids, lot=lot, conditions=tuple(str(c) for c in corps.get("conditions") or [])))


@router.post("/client")
async def client(corps: dict = Body(...)) -> dict[str, Any]:
    """`{"pays": "FR", "usage": "personnel"}` : change ce qui est proposé, n'installe rien."""
    return await _faire(lambda: service.retenir_le_client(str(corps.get("pays") or "").upper(), str(corps.get("usage") or "personnel")))


@router.post("/identite")
async def se_presenter(corps: dict = Body(...)) -> dict[str, Any]:
    """`{"prenom": "Anna", "ville": "Lyon"}`. Vides, Hermes OS s'en passe : rien n'est obligatoire."""
    return await _faire(lambda: service.se_presenter(str(corps.get("prenom") or ""), str(corps.get("ville") or "")))


@router.post("/arreter")
async def arreter() -> dict[str, Any]:
    return await _faire(service.arreter)


@router.post("/retirer")
async def retirer(corps: dict = Body(...)) -> dict[str, Any]:
    return await _faire(lambda: service.retirer(str(corps.get("id") or "")))


@router.post("/accueil")
async def accueil() -> dict[str, Any]:
    return await _faire(service.accueil_vu)


@router.post("/redemarrer")
async def redemarrer() -> dict[str, Any]:
    """Windows seulement : ailleurs, c'est systemd."""
    from installer.systeme import RACINE
    from installer.windows import commande_powershell, script_redemarrer

    if sys.platform != "win32":
        raise HTTPException(409, "ici, Hermes OS se redémarre par systemd")
    if service.en_cours():
        raise HTTPException(409, f"{service.en_cours()} est en cours d'installation : attends la fin")
    r = await asyncio.to_thread(subprocess.run, commande_powershell(script_redemarrer(RACINE)), capture_output=True, text=True,
                                errors="replace", timeout=60, creationflags=SANS_FENETRE)
    if r.returncode:
        raise HTTPException(500, (r.stderr or r.stdout).strip()[-300:])
    return {"redemarre": True}


@router.get("/carte")
async def chercher_dans_la_carte(question: str = Query(..., min_length=2, max_length=400), cible: str = Query("coffre", max_length=120)) -> dict[str, Any]:
    return await _faire(lambda: carte.chercher(question, cible))


@router.get("/carte/cibles")
async def cibles() -> dict[str, Any]:
    return await _faire(lambda: {"cibles": list(carte.cibles())})
