"""Ce que Hermes OS fait et vient de finir, en une liste (2026-12-31).

« À toi » disait déjà tout ce qui attend une décision. Savoir ce qui tourne ou ce qui est fini demandait encore d'ouvrir
l'Atelier, le Dialogue, le Studio et les automatismes. Chaque ligne finie porte son mot de preuve (`backend/preuves.py`).

Lecture seule, par les routes que les écrans emploient déjà, comme `backend/mobile/attente.py`."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime
from typing import Any, Callable, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from backend import preuves as P

router = APIRouter(prefix="/activites", tags=["activites"])
V1 = "/api/v1"
RECENT_S = 86_400
#: Un projet créé par un banc : même règle que `mobile/attente.py`.
_ESSAI = re.compile(r"/(qualif/artefacts|essais-factory)/")
_ARRETS = {"failed": "n'a pas abouti", "cancelled": "annulé", "echouee": "n'a pas abouti", "annulee": "annulée"}


def _ligne(source: str, ident: str, titre: str, etat: str, *, preuve: str = "", detail: str = "", debut: Optional[float] = None,
           fin: Optional[float] = None, vue: str = "", onglet: str = "", dossier: bool = False) -> dict[str, Any]:
    return {"id": f"{source}:{ident}", "cible": ident, "source": source, "titre": titre[:160], "etat": etat, "preuve": preuve,
            "detail": detail[:200], "debut": debut, "fin": fin, "vue": vue, "onglet": onglet, "dossier": dossier}


def _instant(iso: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except ValueError:
        return None


def de_l_atelier(travaux: list[dict[str, Any]], depuis: float, projet: str = "") -> list[dict[str, Any]]:
    lignes = []
    for t in travaux:
        if t.get("archive") or (t.get("projet_id") != projet if projet else _ESSAI.search(str(t.get("workspace") or ""))):
            continue
        commun = dict(debut=t.get("cree_le"), vue="execution", onglet=str(t["id"]))
        ch = t.get("changements") or {}
        if t.get("en_cours"):
            lignes.append(_ligne("atelier", t["id"], t["titre"], "en_cours", **commun))
        elif (t.get("fini_le") or 0) >= depuis:
            if t["statut"] == "COMPLETED":
                lignes.append(_ligne("atelier", t["id"], t["titre"], "fini", preuve=P.de_qualite(ch.get("qualite")),
                                     detail=P.controle(ch.get("verification")), fin=t["fini_le"], dossier=True, **commun))
            else:
                lignes.append(_ligne("atelier", t["id"], t["titre"], "arrete", detail=_ARRETS.get(str(t["statut"]).lower(), ""),
                                     fin=t["fini_le"], dossier=True, **commun))
    return lignes


def des_missions(situation: dict[str, Any], depuis: float) -> list[dict[str, Any]]:
    blocs, lignes = situation.get("travail") or {}, []
    for m in [*(blocs.get("actives") or []), *(blocs.get("recentes") or [])]:
        # « [REVIEWER] … » : une étape d'un travail de l'Atelier, déjà compté.
        if str(m.get("titre") or "").startswith("[") or _ESSAI.search(str((m.get("projet") or {}).get("racine") or "")):
            continue
        fin, commun = _instant(m.get("fini_le")), dict(debut=_instant(m.get("demarre_le")), vue="execution", onglet=str(m["id"]))
        if fin is None:
            lignes.append(_ligne("mission", m["id"], m["titre"], "en_cours", **commun))
        elif fin >= depuis:
            v = m.get("verification") or {}
            if m.get("phase") == "terminee":
                lignes.append(_ligne("mission", m["id"], m["titre"], "fini", preuve=P.de_qualite(m.get("qualite")),
                                     detail=str(v.get("summary") or P.controle(v)), fin=fin, dossier=True, **commun))
            else:
                lignes.append(_ligne("mission", m["id"], m["titre"], "arrete", detail=_ARRETS.get(str(m.get("phase")), ""), fin=fin,
                                     dossier=True, **commun))
    return lignes


def du_dialogue(travaux: dict[str, Any], depuis: float) -> list[dict[str, Any]]:
    lignes = []
    for t in travaux.get("travaux") or []:
        commun = dict(debut=t.get("cree"), vue="conversation", onglet=str(t.get("fille") or t.get("session_id") or ""))
        if t["statut"] == "en_cours":
            lignes.append(_ligne("dialogue", t["id"], t["texte"], "en_cours", **commun))
        elif t["statut"] == "fini" and (t.get("modifie") or 0) >= depuis:
            # Un objectif est relu par un second tour avant d'être dit atteint (`conversation/travaux.py`) : mieux que rien, pas une mesure.
            relu = str(t.get("raison") or "").startswith("vérifié")
            lignes.append(_ligne("dialogue", t["id"], t["texte"], "fini", preuve=P.PARTIEL if relu else P.NON_VERIFIE,
                                 detail=t["raison"] if relu else "une réponse de l'agent, sans contrôle", fin=t["modifie"], **commun))
        elif t["statut"] in ("echec", "arrete") and (t.get("modifie") or 0) >= depuis:
            lignes.append(_ligne("dialogue", t["id"], t["texte"], "arrete", detail=str(t.get("raison") or ""), fin=t["modifie"], **commun))
    return lignes


#: `file_de_nuit.Etat` : un rendu relu conforme par le relecteur automatique n'a pas encore été regardé.
_STUDIO = {"retenu": (P.PARTIEL, "relu par la machine, à regarder"), "rejete": (P.CONTREDIT, "le relecteur voit un défaut"),
           "rendu": (P.NON_VERIFIE, "rendu, pas encore relu"), "indetermine": (P.NON_VERIFIE, "rendu, le relecteur n'a pas tranché")}


def du_studio(nuit: dict[str, Any], depuis: float) -> list[dict[str, Any]]:
    lignes = []
    for p in (nuit.get("rapport") or {}).get("plans") or []:
        ou = (nuit.get("situations") or {}).get(p["identifiant"]) or {}
        titre = " · ".join(x for x in (ou.get("projet"), ou.get("plan") or p["identifiant"]) if x)
        commun = dict(debut=p.get("debut") or None, vue="studio", onglet=str(ou.get("projet") or ""))
        if p["etat"] == "en_cours" and nuit.get("en_cours"):
            lignes.append(_ligne("studio", p["identifiant"], titre, "en_cours", **commun))
        elif (p.get("fin") or 0) >= depuis:
            if p["etat"] in _STUDIO:
                preuve, detail = _STUDIO[p["etat"]]
                lignes.append(_ligne("studio", p["identifiant"], titre, "fini", preuve=preuve, detail=detail, fin=p["fin"], **commun))
            elif p["etat"] in ("echoue", "abandonne"):
                lignes.append(_ligne("studio", p["identifiant"], titre, "arrete", detail=str(p.get("raison") or ""), fin=p["fin"], **commun))
    return lignes


def des_automatismes(d: dict[str, Any], depuis: float) -> list[dict[str, Any]]:
    phrases = {r["id"]: str(r.get("phrase") or r.get("texte") or "") for r in d.get("regles") or []}
    return [_ligne("automatisme", f"{p['regle']}-{int(p['le'])}", phrases.get(p["regle"]) or p.get("sujet") or "Un automatisme",
                   "fini" if p.get("fait") else "arrete", preuve=P.VERIFIE if p.get("fait") else "", detail=str(p.get("detail") or ""),
                   fin=p["le"], vue="automatismes") for p in d.get("passages") or [] if p["le"] >= depuis]


async def relever(lire: Callable, *, maintenant: Optional[float] = None) -> dict[str, Any]:
    depuis = (maintenant or time.time()) - RECENT_S
    sources = (("Atelier", "factory/travaux", de_l_atelier), ("Missions", "cockpit/overview?recentes=20", des_missions),
               ("Dialogue", "assistant/travaux", du_dialogue), ("Studio", "studio/night", du_studio),
               ("Automatismes", "automatismes", des_automatismes))
    lus = await asyncio.gather(*(lire(f"{V1}/{chemin}") for _, chemin, _ in sources))
    lignes, illisibles = [], []
    for (nom, _, composer), brut in zip(sources, lus):
        try:
            if brut is None:
                raise ValueError("lecture impossible")
            lignes += composer(brut, depuis)
        except (AttributeError, KeyError, TypeError, ValueError):
            illisibles.append(nom)
    en_cours = sorted((x for x in lignes if x["etat"] == "en_cours"), key=lambda x: x["debut"] or 0)
    finies = sorted((x for x in lignes if x["etat"] != "en_cours"), key=lambda x: -(x["fin"] or 0))
    return {"en_cours": en_cours, "finies": finies[:40], "illisibles": illisibles}


async def du_projet(lire: Callable, projet: str) -> dict[str, Any]:
    """Tous les travaux de l'Atelier d'un projet, sans limite de date : sa fiche raconte son histoire, pas sa journée."""
    brut = await lire(f"{V1}/factory/travaux")
    lignes = de_l_atelier(brut or [], 0.0, projet)
    return {"en_cours": [x for x in lignes if x["etat"] == "en_cours"], "illisibles": [] if brut is not None else ["Atelier"],
            "finies": sorted((x for x in lignes if x["etat"] != "en_cours"), key=lambda x: -(x["fin"] or 0))}


@router.get("")
async def activites(request: Request, projet: str = Query("", max_length=64)) -> dict[str, Any]:
    from backend.security.jeton_api import jeton

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://hermes-interne", timeout=20.0,
                                 headers={"X-Hermes-Token": jeton()}) as client:
        async def lire(chemin: str) -> Optional[Any]:
            try:
                r = await client.get(chemin)
                return r.json() if r.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                return None

        return await (du_projet(lire, projet) if projet else relever(lire))


@router.get("/{source}/{cible}/dossier")
def dossier(source: str, cible: str) -> Response:
    """Le dossier de preuves : rapport lisible, données, diff, sortie des tests, captures. Les secrets reconnus en sont retirés."""
    faire = {"atelier": P.dossier_atelier, "mission": P.dossier_mission}.get(source)
    if faire is None:
        raise HTTPException(404, "ce genre d'activité n'a pas de dossier de preuves")
    try:
        nom, contenu = faire(cible)
    except (KeyError, LookupError) as exc:
        raise HTTPException(404, "cette activité n'existe plus") from exc
    return Response(contenu, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{nom.encode("ascii", "ignore").decode()}"'})
