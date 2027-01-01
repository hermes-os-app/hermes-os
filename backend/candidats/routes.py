"""Les modèles repérés, leur fiche et leur essai (audit E8)."""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Body, HTTPException, Query

from backend.candidats import catalogue, fiche, suivi

router = APIRouter(prefix="/candidats", tags=["candidats"])


def _faire(geste: Callable[[], Any]) -> dict[str, Any]:
    try:
        geste()
    except KeyError as exc:
        raise HTTPException(404, "ce sujet n'est plus gardé") from exc
    except suivi.SuiviRefuse as exc:
        raise HTTPException(422, str(exc)) from exc
    except fiche.FicheImpossible as exc:
        raise HTTPException(502, str(exc)) from exc
    return lire()


@router.get("")
def lire() -> dict[str, Any]:
    return {"candidats": suivi.lister()}


@router.post("")
def garder(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _faire(lambda: suivi.garder(str(corps.get("sujet") or ""), str(corps.get("extrait") or "")))


@router.get("/catalogue")
def parcourir(q: str = Query("", max_length=120), tri: str = "tendance", genre: str = "tous", nombre: int = 24) -> dict[str, Any]:
    try:
        return suivi.parcourir(q, tri, genre, nombre)
    except fiche.FicheImpossible as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/disque")
def disque() -> dict[str, Any]:
    return {"fichiers": [{k: f[k] for k in ("chemin", "nom", "gio")} for f in catalogue.sur_le_disque()]}


@router.post("/ouvrir")
def ouvrir(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """`adresse` (dépôt, page, lien direct) ou `chemin` (un fichier que `/disque` a listé)."""
    vu: dict[str, Any] = {}
    return {**_faire(lambda: vu.update(suivi.ouvrir(str(corps.get("adresse") or ""), str(corps.get("chemin") or "")))), "ouvert": vu.get("id")}


@router.post("/{id_}/emploi")
def employer(id_: str) -> dict[str, Any]:
    return _faire(lambda: suivi.employer(id_))


@router.delete("/{id_}/emploi")
def cesser(id_: str) -> dict[str, Any]:
    return _faire(lambda: suivi.cesser(id_))


@router.post("/{id_}/fiche")
def etablir(id_: str, corps: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    return _faire(lambda: suivi.etablir(id_, str(corps.get("depot") or "")))


@router.post("/{id_}/essai")
def programmer(id_: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """`quand` : `nuit` (défaut) ou `maintenant`."""
    faire = suivi.lancer if corps.get("quand") == "maintenant" else suivi.programmer
    return _faire(lambda: faire(id_, str(corps.get("fichier") or ""), bool(corps.get("images"))))


@router.delete("/{id_}/essai")
def annuler(id_: str) -> dict[str, Any]:
    return _faire(lambda: suivi.annuler(id_))


@router.delete("/{id_}")
def retirer(id_: str) -> dict[str, Any]:
    return _faire(lambda: suivi.retirer(id_))
