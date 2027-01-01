"""Les automatismes à l'écran (audit E7)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.automatismes import moteur, regles

router = APIRouter(prefix="/automatismes", tags=["automatismes"])


def _etat() -> dict[str, Any]:
    from backend.services import routines_agent

    try:
        routines = [{"id": i, "nom": str(j.get("name") or i)} for i, j in routines_agent.routines_du_disque().items()
                    if routines_agent.statut(j) == routines_agent.APPROUVEE]
    except Exception:  # noqa: BLE001 - l'agent absent ne ferme pas l'écran
        routines = []
    return {"regles": regles.lister(), "passages": regles.passages(),
            "quand": [{"id": i, "phrase": v[0]} for i, v in regles.DECLENCHEURS.items()],
            "alors": [{"id": i, "phrase": v[0], "reglage": v[1]} for i, v in regles.GESTES.items()], "routines": routines}


@router.get("")
def lire() -> dict[str, Any]:
    return _etat()


@router.post("")
def creer(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        regles.enregistrer(corps)
    except regles.RegleRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return _etat()


@router.post("/essai")
def essayer(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """À blanc : dit ce qui partirait, n'envoie rien, ne consigne rien."""
    try:
        r = regles.valider(corps)
    except regles.RegleRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return moteur.executer({**r, "id": "essai"}, essai=True)


@router.post("/signal")
def signaler(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Un service de la maison (Home Assistant, Coolify, un script) dit qu'il s'est passé quelque chose. Même jeton que toute
    l'API ; un signal ne choisit pas ce qui se passe, il réveille les règles que l'opérateur a écrites pour lui."""
    nom, message = (" ".join(str(corps.get(k) or "").split())[:n] for k, n in (("nom", 60), ("message", 160)))
    if not nom:
        raise HTTPException(422, "donne un nom au signal")
    sujet = f"{nom}, {message}" if message else nom
    regles_visees = [regles.phrase(r) for r, _ in regles.concernees("automatismes.signal", {"sujet": sujet})]
    moteur.observer("automatismes.signal", {"sujet": sujet})
    return {"sujet": sujet, "regles": regles_visees}


@router.patch("/{id_}")
def modifier(id_: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        regles.basculer(id_, bool(corps["active"])) if set(corps) == {"active"} else regles.enregistrer(corps, id_)
    except KeyError as exc:
        raise HTTPException(404, "cette règle n'existe plus") from exc
    except regles.RegleRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return _etat()


@router.delete("/{id_}")
def retirer(id_: str) -> dict[str, Any]:
    try:
        regles.retirer(id_)
    except KeyError as exc:
        raise HTTPException(404, "cette règle n'existe plus") from exc
    return _etat()
