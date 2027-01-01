"""« Lancer cette nuit » : des plans préparés qui partent à l'heure dite, écran fermé (2026-12-16).

Préparer sa file à 18 h et la lancer à 1 h demandait d'être encore là à 1 h. Les plans attendent dans un fichier, pas en
mémoire : un redémarrage du backend entre-temps ne les perd pas. À l'heure dite, ils passent par la même porte que le
bouton « Lancer » (`routes.nuit`), avec ses contrôles et son respect du briefing.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable, Optional

from backend.studio import emplacements

logger = logging.getLogger("hermes_os.studio.programme")

#: Au-delà, la machine était éteinte à l'heure dite : lancer en plein jour prendrait la carte sans prévenir.
RETARD_MAX_S = 3 * 3600
_PAS_S = 20.0
_VERROU = threading.Lock()
_fil: Optional[threading.Thread] = None


def _chemin() -> str:
    return emplacements.travail("nuit", "programme.json")


def lire() -> Optional[dict[str, Any]]:
    try:
        with open(_chemin(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _ecrire(d: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(_chemin()), exist_ok=True)
    with open(_chemin() + ".part", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(_chemin() + ".part", _chemin())


def programmer(plans: list[dict[str, Any]], a: float) -> dict[str, Any]:
    if not plans:
        raise ValueError("aucun plan à programmer")
    if not time.time() < a < time.time() + 48 * 3600:
        raise ValueError("l'heure de départ doit tomber dans les deux jours qui viennent")
    with _VERROU:
        _ecrire({"a": a, "plans": plans, "erreur": ""})
    demarrer()
    return {"a": a, "plans": len(plans)}


def annuler() -> list[dict[str, Any]]:
    """Retire le départ prévu et rend ses plans, pour que l'écran les remette parmi les préparés."""
    with _VERROU:
        d = lire() or {}
        try:
            os.remove(_chemin())
        except FileNotFoundError:
            pass
    return d.get("plans") or []


def passer(maintenant: float, lancer: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:
    """Un tour : lance ce qui est dû. Vrai si un départ a eu lieu. Un refus reste lisible à l'écran, plans compris."""
    with _VERROU:
        d = lire()
        if not d or d.get("erreur") or maintenant < float(d.get("a") or 0):
            return False
        if maintenant > float(d["a"]) + RETARD_MAX_S:
            _ecrire({**d, "erreur": "pas lancé : la machine était éteinte à l'heure dite"})
            return False
        try:
            r = lancer({"plans": d["plans"], "ajouter": True})
        except Exception as e:  # noqa: BLE001 — un départ raté doit se lire au matin, pas disparaître avec son fil
            logger.exception("départ programmé en échec")
            r = {"success": False, "error": f"{type(e).__name__}: {e}"}
        if not r.get("success"):
            _ecrire({**d, "erreur": str(r.get("error") or "refusé sans raison")[:300]})
            return False
        os.remove(_chemin())
        logger.info("départ programmé : %d plan(s)", len(d["plans"]))
        return True


def demarrer() -> None:
    """Un seul fil, tant qu'il reste un départ à attendre ; appelé au démarrage du backend et à chaque programmation."""
    global _fil
    if lire() is None or (_fil is not None and _fil.is_alive()):
        return

    def tourner() -> None:
        from backend.studio.routes import nuit

        while (d := lire()) and not d.get("erreur"):
            passer(time.time(), nuit)
            time.sleep(_PAS_S)

    _fil = threading.Thread(target=tourner, name="studio-programme", daemon=True)
    _fil.start()


__all__ = ["annuler", "demarrer", "lire", "passer", "programmer"]
