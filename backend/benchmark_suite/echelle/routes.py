"""Les routes du banc. Aucune mesure n'affecte un modèle : `appliquer` est le seul geste qui change un rôle, et il vient de l'opérateur."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from backend.benchmark_suite.echelle.moteur import get_moteur_banc
from backend.benchmark_suite.echelle.roles import COMPETENCES, ROLES, engendrer

router = APIRouter(prefix="/banc", tags=["banc"])


@router.get("")
async def handle_vue() -> dict[str, Any]:
    return await asyncio.to_thread(get_moteur_banc().vue)


@router.post("/mesures")
def handle_demander(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        pid = get_moteur_banc().demander(str(corps.get("genre") or ""), [str(m) for m in corps.get("modeles") or []],
                                         str(corps.get("role") or ""), nuit=bool(corps.get("nuit")), serie=int(corps.get("serie") or 0),
                                         rapide=bool(corps.get("rapide")))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id": pid}


@router.get("/conseils")
async def handle_conseils() -> dict[str, Any]:
    """Les conseils seuls, pour le Foyer et le téléphone."""
    v = await asyncio.to_thread(get_moteur_banc().vue)
    return {"conseils": [{"role": r["role"], "en_place": r["titulaire"].get("modele"), **r["conseil"]} for r in v["roles"]]}


@router.post("/nuit")
def handle_nuit(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return {"ids": get_moteur_banc().demander_nuit([str(m) for m in corps.get("modeles") or []])}
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/mesures/{pid}")
def handle_mesure(pid: str) -> dict[str, Any]:
    p = get_moteur_banc().memoire.passe(pid)
    if p is None:
        raise HTTPException(404, "mesure inconnue")
    return p


@router.post("/mesures/{pid}/arreter")
def handle_arreter(pid: str) -> dict[str, Any]:
    if not get_moteur_banc().arreter(pid):
        raise HTTPException(409, "cette mesure n'est ni en cours ni en attente")
    return {"arrete": True}


@router.get("/reponses")
def handle_reponses(modele: str = Query(...), competence: str = Query("")) -> dict[str, Any]:
    if competence and competence not in (*COMPETENCES, "cas"):
        raise HTTPException(422, "compétence inconnue")
    lignes = get_moteur_banc().memoire.reponses(modele=modele, competences=[competence] if competence else None)
    return {"reponses": lignes[::-1][:300]}


@router.get("/reponses/{reglage}/{epreuve}")
async def handle_reponse(reglage: str, epreuve: str) -> dict[str, Any]:
    """Une réponse et son énoncé, engendré à nouveau depuis sa graine : de quoi juger le juge."""
    m = get_moteur_banc()
    r = m.memoire.reponse(reglage, epreuve)
    if r is None:
        raise HTTPException(404, "réponse inconnue")
    if r["competence"] == "cas":
        cas = next((c for c in m.memoire.cas() if epreuve.split(":")[1] == c["id"]), None)
        return {**r, "enonce": cas["question"] if cas else "", "image": None}
    e = await asyncio.to_thread(engendrer, r["competence"], r["niveau"], r["graine"])
    contenu = e.messages[-1]["content"]
    texte = contenu if isinstance(contenu, str) else contenu[0]["text"]
    image = None if isinstance(contenu, str) else contenu[1]["image_url"]["url"]
    return {**r, "enonce": texte[:20000], "image": image}


@router.post("/cas")
def handle_ajouter_cas(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    question = str(corps.get("question") or "").strip()
    attendus = [str(a).strip() for a in corps.get("attendus") or [] if str(a).strip()]
    interdits = [str(a).strip() for a in corps.get("interdits") or [] if str(a).strip()]
    if not question or not (attendus or interdits):
        raise HTTPException(422, "il faut une question, et au moins un texte attendu ou interdit dans la réponse")
    if len(question) > 20000:
        raise HTTPException(422, "question trop longue (20 000 caractères au plus)")
    return {"id": get_moteur_banc().memoire.ajouter_cas(question, attendus, interdits, str(corps.get("source") or "main")[:24])}


@router.delete("/cas/{cid}")
def handle_retirer_cas(cid: str) -> dict[str, Any]:
    if not get_moteur_banc().memoire.retirer_cas(cid):
        raise HTTPException(404, "cas inconnu")
    return {"retire": True}


@router.post("/appliquer")
def handle_appliquer(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    role, modele = str(corps.get("role") or ""), str(corps.get("modele") or "")
    if role not in ROLES:
        raise HTTPException(422, "rôle inconnu du banc")
    from backend.benchmark_suite.qualif.attribution import appliquer

    try:
        return {"etat": appliquer(role, modele)}
    except Exception as exc:  # noqa: BLE001 - un refus de compatibilité se dit tel quel à l'opérateur
        raise HTTPException(409, str(exc)) from exc
