"""Chaque nuit, Hermes OS s'utilise lui-même (2026-12-26) : une question, un petit travail d'Atelier, une image.

L'Atelier est resté bloqué du 27 novembre au 23 décembre pendant que toute la suite de tests passait. Ces trois essais
suivent donc le même chemin que l'opérateur, par les routes HTTP du backend, et jugent le résultat, jamais la réponse
« success ». Rien ne part si la carte sert à autre chose, et tout s'arrête avant le chargement du briefing (4 h 30).

Aucun code écrit par un modèle n'est exécuté ici : le fichier de l'Atelier est lu, pas lancé.
"""
from __future__ import annotations

import ast
import asyncio
import json
import logging
import os
import shutil
import time
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.core.ecriture_atomique import ecrire_texte
from backend.core import etat

logger = logging.getLogger("hermes_os.essai_de_nuit")

FENETRE = (1.0, 2.5)
FIN = 4.25
NOM = "Essai de nuit"
QUESTION = "Combien font 17 × 23 ? Réponds par le nombre seul."
DEMANDE = ("Écris un seul fichier `somme.py` avec une fonction `somme(a, b)` qui rend a + b, "
           "et un test pytest `test_somme.py`. Rien d'autre.")
LIBELLES = {"question": "Une question au chat", "atelier": "Un petit travail d'Atelier", "image": "Une image au Studio"}


#: Demandé d'un clic en plein jour, l'essai s'annulait au bout de 20 s : « pas fini avant 4 h 15 » (2026-12-26).
DUREE_A_LA_DEMANDE_S = 45 * 60
_a_la_demande: ContextVar[bool] = ContextVar("essai_a_la_demande", default=False)


class Passe(Exception):
    """L'essai n'a pas pu avoir lieu, sans que rien soit cassé (Studio éteint, carte prise)."""


def _fichier() -> Path:
    return etat.chemin("config", "essai_de_nuit.json")


def resultat() -> dict[str, Any] | None:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _garder(r: dict[str, Any]) -> None:
    ecrire_texte(_fichier(), json.dumps(r, ensure_ascii=False, indent=1))


def _exiger(condition: object, dit: str) -> None:
    if not condition:
        raise RuntimeError(dit)


def _client() -> Any:
    import httpx

    from backend.security.jeton_api import jeton

    base = os.environ.get("HERMES_OS_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"
    return httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(30, read=600), headers={"X-Hermes-Token": jeton()})


async def question(c: Any, _precedent: dict[str, Any]) -> dict[str, Any]:
    """Une conversation éphémère : l'essai ne s'ajoute ni à la liste, ni aux souvenirs."""
    sid = (await c.post("/conversation/start", json={"ephemere": True})).json()["session_id"]
    depart, premier, texte = time.monotonic(), None, ""
    try:
        async with c.stream("POST", "/conversation/stream", json={"session_id": sid, "message": QUESTION, "discret": True}) as r:
            async for ligne in r.aiter_lines():
                evt = json.loads(ligne) if ligne.strip() else {}
                if evt.get("kind") == "error":
                    raise RuntimeError(str(evt.get("error"))[:300])
                if evt.get("kind") == "content":
                    premier = premier or time.monotonic() - depart
                    texte += str(evt.get("text") or "")
        _exiger("391" in texte, f"à « 17 × 23 », il a répondu « {texte.strip()[:80] or 'rien'} »")
    finally:
        await c.delete(f"/conversation/{sid}")
    return {"dit": f"réponse juste, premier mot en {premier or 0:.0f} s".replace(".", ","), "premier_mot_s": round(premier or 0, 1)}


def _dossier() -> Path:
    """Sous `essais-factory/` : les listes de l'Atelier et « T'attend » reconnaissent un essai à son dossier."""
    return etat.chemin("essais-factory", "nuit", "x").parent


async def atelier(c: Any, precedent: dict[str, Any]) -> dict[str, Any]:
    # Sans modèle principal possible, l'agent n'a pas la place de ses outils : l'essai occupait un PC léger la nuit entière pour rien (2027-01-01).
    elements = (await c.get("/installation")).json().get("elements") or []
    if any(e.get("id") == "principal" and e.get("etat") == "impossible" for e in elements):
        raise Passe("aucun modèle que ce PC peut charger ne mène un travail de l'Atelier")
    d = _dossier()
    if precedent.get("travail"):
        # Annulé d'abord : un travail bloqué ne s'efface pas, et tenait le projet. Un échec empêchait tous les essais d'après (2026-12-30).
        await c.post(f"/factory/travaux/{precedent['travail']}/annuler")
        await c.delete(f"/factory/travaux/{precedent['travail']}")
    # Vidé à chaque fois : le fichier d'hier ferait passer l'essai d'aujourd'hui.
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    projet = (await c.post("/projects", json={"name": NOM, "root_path": str(d), "tags": ["essai"]})).json()["id"]
    await c.post(f"/projects/{projet}/validate")
    rep = await c.post("/factory/travaux", json={"titre": NOM, "demande": DEMANDE, "projet_id": projet, "origine": "banc",
                                                  "rapide": True, "sur_branche": False})
    _exiger(rep.status_code < 300, f"travail refusé : {rep.text[:200]}")
    tid, debut = rep.json()["id"], time.monotonic()
    precedent["travail"] = tid
    while True:
        await asyncio.sleep(20)
        t = (await c.get(f"/factory/travaux/{tid}")).json()
        if t["statut"] in ("COMPLETED", "WAITING_APPROVAL"):
            break
        _exiger(t["statut"] not in ("BLOCKED", "FAILED", "CANCELLED", "PAUSED"),
                f"travail arrêté : {str((t.get('changements') or {}).get('echec') or t.get('raison_blocage') or t['statut'])[:250]}")
        if time.monotonic() - debut > DUREE_A_LA_DEMANDE_S if _a_la_demande.get() else _heure() >= FIN:
            await c.post(f"/factory/travaux/{tid}/annuler")
            raise RuntimeError("travail pas fini en 45 minutes" if _a_la_demande.get() else "travail pas fini avant 4 h 15")
    ecrit = d / "somme.py"
    _exiger(ecrit.is_file(), "travail dit fini, mais somme.py n'existe pas")
    noms = {n.name for n in ast.walk(ast.parse(ecrit.read_text(encoding="utf-8"))) if isinstance(n, ast.FunctionDef)}
    _exiger("somme" in noms, "travail dit fini, mais la fonction demandée manque")
    return {"dit": "fichier demandé écrit et relu sur le disque", "travail": tid}


async def image(c: Any, precedent: dict[str, Any]) -> dict[str, Any]:
    ancien = Path(str(precedent.get("fichier") or ""))
    if "essai-de-nuit" in ancien.name:  # seulement celle que cet essai a faite
        ancien.unlink(missing_ok=True)
    if not await asyncio.to_thread(_studio_allume):
        # La nuit, un ComfyUI arrêté le reste : c'est le choix de l'opérateur, pas une panne. Son clic, lui, vaut démarrage.
        if not _a_la_demande.get():
            raise Passe("ComfyUI est arrêté : l'image n'a pas été essayée")
        d = (await c.post("/studio/comfyui/restart", json={})).json()
        _exiger(bool(d.get("success")), f"ComfyUI ne démarre pas : {str(d.get('raison') or d.get('error'))[:200]}")
    demande = await c.post("/studio/night", json={"plans": [{
        "gabarit": "krea2_image", "consigne": "Une braise orange sur de la cendre grise, gros plan.",
        "parametres": {"largeur": 512, "hauteur": 512, "prefixe": "essai-de-nuit"}, "minutes": 15}]})
    r = demande.json()
    if not r.get("success"):
        raise Passe(f"Studio indisponible : {str(r.get('error') or r.get('raison') or demande.status_code)[:200]}")
    for _ in range(90):
        await asyncio.sleep(10)
        n = (await c.get("/studio/night")).json()
        if not n.get("en_cours"):
            break
    plan = ((n.get("rapport") or {}).get("plans") or [{}])[-1]
    f = Path(str((plan.get("fichiers") or [""])[-1]))
    _exiger(f.is_file() and f.stat().st_size > 10_000, f"aucune image sur le disque : {str(plan.get('raison') or plan.get('etat'))[:200]}")
    return {"dit": "image rendue et présente sur le disque", "fichier": str(f)}


def _studio_allume() -> bool:
    from backend.studio.comfyui import pid_du_serveur

    return pid_du_serveur() is not None


def _heure() -> float:
    t = datetime.now()
    return t.hour + t.minute / 60


def _libre() -> bool:
    from backend.candidats.suivi import carte_libre
    from backend.runtime import planning_carte

    return carte_libre() and not planning_carte.refus_de_fond("essai_de_nuit")


async def passer(etapes: tuple[Any, ...] = (question, atelier, image), *, borne: bool = True) -> dict[str, Any]:
    """Les essais l'un après l'autre ; l'échec de l'un n'empêche pas les suivants."""
    avant = (resultat() or {}).get("essais") or {}
    essais: dict[str, Any] = {}
    _a_la_demande.set(not borne)
    async with _client() as c:
        for f in etapes:
            nom, garde = f.__name__, dict(avant.get(f.__name__) or {})
            depart = time.monotonic()
            if borne and (not _libre() or _heure() >= FIN - 0.25):
                essais[nom] = {**garde, "etat": "passe", "dit": "la carte servait à autre chose"}
                continue
            try:
                essais[nom] = {**garde, "etat": "ok", **await f(c, garde)}
            except Passe as exc:
                essais[nom] = {**garde, "etat": "passe", "dit": str(exc)}
            except Exception as exc:  # noqa: BLE001 - l'échec d'un essai est son résultat
                logger.warning("essai de nuit « %s »", nom, exc_info=True)
                essais[nom] = {**garde, "etat": "echec", "dit": str(exc)[:300] or type(exc).__name__}
            essais[nom]["duree_s"] = round(time.monotonic() - depart)
    r = {"le": time.time(), "essais": essais}
    _garder(r)
    return r


def echecs(r: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    r = resultat() if r is None else r
    return [(LIBELLES.get(n, n), e["dit"]) for n, e in ((r or {}).get("essais") or {}).items() if e.get("etat") == "echec"]


async def boucle() -> None:
    from backend.progres import battements

    while True:
        await asyncio.sleep(600)
        r = resultat()
        deja = r is not None and time.time() - r["le"] < 12 * 3600
        if deja or not FENETRE[0] <= _heure() < FENETRE[1] or not _libre():
            continue
        try:
            await passer()
            battements.battre("essai_de_nuit")
        except Exception as e:  # noqa: BLE001
            logger.exception("essai de nuit")
            battements.battre("essai_de_nuit", erreur=f"{type(e).__name__} : {e}")
