"""La séance d'essais d'un téléphone (audit F9) : ce que lui seul peut constater.

Le PC sait qu'il a envoyé une notification, jamais qu'elle a sonné écran verrouillé ; jusqu'au 2026-12-23, l'avis de fin de
rendu n'était vérifié que par son envoi. Le téléphone rend compte, et la Garde montre le dernier résultat."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

from backend.core import etat

#: Le temps de poser le téléphone et de laisser l'écran se verrouiller.
DELAI_NOTIFICATION_S = 15
ESSAIS = ("liaison", "micro", "son", "notification", "reseau")
_verrou = threading.Lock()


def _fichier() -> Path:
    return etat.chemin("mobile", "essais.json")


def _tous() -> dict[str, Any]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def de(appareil_id: str) -> Optional[dict[str, Any]]:
    return _tous().get(appareil_id)


def enregistrer(appareil_id: str, resultats: Any) -> dict[str, Any]:
    r = resultats if isinstance(resultats, dict) else {}
    propre = {e: {"ok": bool(r[e].get("ok")), "detail": str(r[e].get("detail") or "")[:160]} for e in ESSAIS if isinstance(r.get(e), dict)}
    seance = {"le": time.time(), "resultats": propre}
    with _verrou:
        tous = {**_tous(), appareil_id: seance}
        f = _fichier()
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix(".tmp")
        t.write_text(json.dumps(tous, ensure_ascii=False), encoding="utf-8")
        t.replace(f)
    return seance
