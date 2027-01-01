"""Ce que le téléphone a noté pendant que le PC était éteint : rangé au carnet au retour, à l'heure où c'était dit.

« Dans une heure », dicté à 14 h et reçu à 18 h, valait 15 h : le rappel sonne aussitôt, en retard mais pas perdu. Rien d'autre que le
carnet ne s'exécute ici : une phrase vieille de deux heures ne lance ni travail, ni geste, ni recherche.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from typing import Any

from backend.core.ecriture_atomique import ecrire_texte
from backend.core import etat
from backend.jarvis import comprendre, dates
from backend.jarvis.carnet import carnet
from backend.jarvis.cerveau import cerveau
from backend.mobile.commandes import normaliser

LOT_MAX, AGE_MAX_S, RETENUS = 50, 30 * 86400.0, 300
_verrou = threading.Lock()


def _fichier() -> Any:
    return etat.chemin("jarvis", "hors_ligne.json")


def _recus() -> list[str]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return [str(x) for x in d] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _retenir(ident: str) -> bool:
    """Faux si cette phrase a déjà été rangée : le réseau peut couper entre le rangement et l'accusé de réception."""
    with _verrou:
        vus = _recus()
        if ident in vus:
            return False
        f = _fichier()
        f.parent.mkdir(parents=True, exist_ok=True)
        ecrire_texte(f, json.dumps([*vus, ident][-RETENUS:]))
        return True


async def _ranger(texte: str, dit_a: datetime) -> str:
    demandes: list[dict[str, str]] = []
    if cerveau().pret:
        demandes, _ = await cerveau().demandes(texte, "")
        demandes = [d for d in demandes if d["operation"] == "ajouter"]
    if demandes:
        r = comprendre.executer(demandes, maintenant=dit_a)
        if r.crees:
            return " ".join(r.phrases)
    plat = normaliser(texte)
    if plat.startswith(("rappelle moi", "n oublie pas", "fais moi penser")):
        cibles, repete = dates.echeances(plat, dit_a)
        if not cibles and (d := dates.duree(plat)):
            cibles = [datetime.fromtimestamp(dit_a.timestamp() + d[0])]
        if cibles:
            carnet().ajouter_rappel(texte, cibles[0].timestamp(), repete=repete if repete and repete != "?" else "")
            return f"Rappel posé {dates.lisible(cibles[0], datetime.now())}."
    # Pas compris, ou le modèle dort : gardé tel quel, jamais perdu.
    carnet().noter(texte)
    return "Gardé en note."


async def recevoir(entrees: list[dict[str, Any]]) -> list[dict[str, str]]:
    faits, maintenant = [], time.time()
    for e in entrees[:LOT_MAX]:
        ident, texte = str(e.get("id") or "")[:64], " ".join(str(e.get("texte") or "").split())[:500]
        if not ident:
            continue
        if texte and _retenir(ident):
            try:
                le = float(e.get("le") or maintenant)
            except (TypeError, ValueError):
                le = maintenant
            le = le if maintenant - AGE_MAX_S < le <= maintenant else maintenant
            faits.append({"id": ident, "texte": texte, "dit": await _ranger(texte, datetime.fromtimestamp(le))})
        else:
            faits.append({"id": ident, "texte": texte, "dit": ""})
    return faits
