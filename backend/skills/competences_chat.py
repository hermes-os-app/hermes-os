"""Les compétences annoncées au chat, ce qu'elles pèsent et si elles servent (2026-12-27).

L'agent les énumère toutes au début de chaque conversation : 84 lignes, 3 200 jetons, et cinquante-neuf jamais ouvertes en deux
mois. En ranger une la retire du chat seulement : ni le fichier, ni les missions, ni la configuration de l'opérateur ne changent."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

JOURS = 60
_verrou = threading.Lock()


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("conversation", "competences_rangees.json")


def rangees() -> list[str]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return sorted({str(n) for n in d if n}) if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def ranger(noms: list[str], rangee: bool) -> list[str]:
    with _verrou:
        avant = set(rangees())
        apres = sorted(avant | set(noms) if rangee else avant - set(noms))
        f = _fichier()
        f.parent.mkdir(parents=True, exist_ok=True)
        provisoire = f.with_suffix(".tmp")
        provisoire.write_text(json.dumps(apres, ensure_ascii=False, indent=1), encoding="utf-8")
        provisoire.replace(f)
    return apres


def ouvertures(jours: int = JOURS, *, chemin: Path | None = None) -> dict[str, int] | None:
    """Combien de fois l'agent a ouvert chaque compétence. `None` : sa base ne se lit pas, ce qui n'est pas « jamais ouverte »."""
    from backend.services.echecs_outils import base

    compte: Counter[str] = Counter()
    try:
        with sqlite3.connect(f"file:{chemin or base()}?mode=ro", uri=True, timeout=5) as c:
            lignes = c.execute("SELECT tool_calls FROM messages WHERE role='assistant' AND tool_calls LIKE '%skill_view%' AND timestamp > ?",
                               (time.time() - jours * 86400,)).fetchall()
    except sqlite3.Error:
        return None
    for (brut,) in lignes:
        try:
            for appel in json.loads(brut):
                f = appel.get("function") or {}
                if f.get("name") == "skill_view":
                    compte[str(json.loads(f.get("arguments") or "{}").get("name") or "").split(":")[-1].split("/")[-1]] += 1
        except (ValueError, AttributeError, TypeError):
            continue
    compte.pop("", None)
    return dict(compte)


def bilan() -> dict[str, Any]:
    """La dernière pesée d'un départ, chaque compétence avec son usage."""
    from backend.runtime import poids_du_depart

    pesee, usage, cachees = poids_du_depart.dernier(), ouvertures(), rangees()
    for c in pesee.get("competences") or []:
        c["ouvertures"] = None if usage is None else usage.get(c["nom"].split(":")[-1].split("/")[-1], 0)
    return {"pesee": pesee or None, "rangees": cachees, "jours": JOURS}
