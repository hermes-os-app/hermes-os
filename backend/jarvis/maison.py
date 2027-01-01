"""Où en est Hermes OS, dit par Jarvis (2026-12-25).

Demandé à voix haute, « il reste des rendus au Studio ? » recevait une réponse inventée, ou lançait une mission de l'agent pour lire une
route locale. Le modèle dit seulement de quoi on parle ; la phrase vient d'ici, à partir de ce que rendent les routes du Cockpit : un
chiffre d'état ne se rédige pas.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any, Awaitable, Callable

from backend.jarvis import dates

logger = logging.getLogger(__name__)

SUJETS = ("studio", "atelier", "bancs", "disque", "accords", "routines", "tout")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["sujet"],
          "properties": {"sujet": {"type": "string", "enum": list(SUJETS)}}}
DELAI_S = 6.0
GIO = 1e9


def _n(n: int, mot: str, pluriel: str = "") -> str:
    return f"{n} {mot}" if n < 2 else f"{n} {pluriel or mot + 's'}"


async def _lire(chemin: str) -> Any:
    import httpx

    from backend.security.jeton_api import jeton

    base = os.environ.get("HERMES_OS_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"
    async with httpx.AsyncClient(base_url=base, timeout=DELAI_S, headers={"X-Hermes-Token": jeton()}) as client:
        r = await client.get(base + chemin)
        r.raise_for_status()
        return r.json()


async def _studio(lire: Callable[[str], Awaitable[Any]]) -> str:
    file, nuit = await asyncio.gather(lire("/studio/queue"), lire("/studio/night"))
    enc, att = int(file.get("en_cours") or 0), int(file.get("en_attente") or 0)
    if enc or att:
        return f"Le Studio travaille : {enc} rendu en cours, {att} en attente."
    compte = (nuit.get("rapport") or {}).get("compte") or {}
    echecs = sum(int(compte.get(k) or 0) for k in ("echoue", "abandonne"))
    if nuit.get("en_cours"):
        return "La file du Studio tourne encore."
    return "Aucun rendu en cours au Studio." + (f" La dernière file a eu {_n(echecs, 'échec')}." if echecs else "")


async def _atelier(lire: Callable[[str], Awaitable[Any]]) -> str:
    e = await lire("/factory/etat")
    etats = e.get("par_etat") or {}
    actifs = int(e.get("actifs") or 0)
    attente = int(etats.get("WAITING_APPROVAL") or 0)
    bloques = int(etats.get("BLOCKED") or 0)
    bouts = [f"{_n(actifs, 'travail', 'travaux')} en cours" if actifs else "aucun travail en cours"]
    if attente:
        bouts.append(f"{_n(attente, 'attend', 'attendent')} ton accord")
    if bloques:
        bouts.append(f"{_n(bloques, 'bloqué')}")
    return f"À l'Atelier : {', '.join(bouts)}."


async def _bancs(lire: Callable[[str], Awaitable[Any]]) -> str:
    v = await lire("/banc")
    actives = [v["active"]] if v.get("active") else []
    attente = [p for p in v.get("passes") or [] if p.get("statut") == "en_attente"]
    if not actives and not attente:
        return "Aucune mesure de modèle en cours."
    bouts = []
    if actives:
        bouts.append("une mesure de modèle tourne")
    if attente:
        bouts.append(f"{_n(len(attente), 'mesure')} en attente")
    phrase = " et ".join(bouts)
    return phrase[:1].upper() + phrase[1:] + "."


async def _disque(lire: Callable[[str], Awaitable[Any]]) -> str:
    d = (await lire("/stockage")).get("disque") or {}
    libre, total = d.get("libre"), d.get("total")
    if not libre or not total:
        return "Je n'ai pas encore mesuré le disque."
    part = 100 * libre / total
    return f"Il reste {round(libre / GIO)} gigaoctets sur le disque, {round(part)} %." + (" C'est peu." if part < 10 else "")


async def _accords(lire: Callable[[str], Awaitable[Any]]) -> str:
    r = await lire("/security/approvals")
    attente = [a for a in (r if isinstance(r, list) else r.get("approvals") or []) if a.get("status") == "pending"]
    if not attente:
        return "Rien n'attend ton accord."
    return f"{_n(len(attente), 'demande attend', 'demandes attendent')} ton accord. La première : {str(attente[0].get('description') or '')[:140]}."


async def _routines(lire: Callable[[str], Awaitable[Any]]) -> str:
    r = await lire("/bridge/agent/routines")
    actives = [x for x in r.get("elements") or [] if x.get("active")]
    if not actives:
        return "Aucune routine active."
    maintenant, phrases = datetime.now(), []
    for x in actives[:3]:
        bouts = [str(x.get("nom"))]
        if x.get("dernier"):
            quand = datetime.fromisoformat(x["dernier"]).replace(tzinfo=None)
            jour = {0: "aujourd'hui", 1: "hier"}.get((maintenant.date() - quand.date()).days, f"le {quand.day}")
            bouts.append(f"{'passé' if x.get('dernier_statut') == 'ok' else 'en échec'} {jour} à {quand.hour} h {quand.minute:02d}")
        if x.get("prochain"):
            bouts.append(f"prochain passage {dates.lisible(datetime.fromisoformat(x['prochain']).replace(tzinfo=None), maintenant)}")
        phrases.append(", ".join(bouts) + ".")
    return " ".join(phrases)


_DIRE = {"studio": _studio, "atelier": _atelier, "bancs": _bancs, "disque": _disque, "accords": _accords, "routines": _routines}
_LIBELLES = {"studio": "le Studio", "atelier": "l'Atelier", "bancs": "les mesures", "disque": "le disque", "accords": "les accords",
             "routines": "les routines"}


async def dire(sujet: str, lire: Callable[[str], Awaitable[Any]] = _lire) -> list[str]:
    """Une phrase par sujet. Un service muet se dit, il ne se devine pas."""
    async def un(nom: str) -> str:
        try:
            return await _DIRE[nom](lire)
        except Exception as exc:  # noqa: BLE001 — dit à l'opérateur
            logger.warning("état de %s illisible : %r", nom, exc)
            return f"Je n'arrive pas à lire l'état pour {_LIBELLES[nom]}."

    return list(await asyncio.gather(*(un(n) for n in (_DIRE if sujet == "tout" else [sujet if sujet in _DIRE else "studio"]))))
