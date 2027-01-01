"""Où passe le temps d'une intervention : appels de modèle, jetons, compactions, lus dans le journal de Hermes Agent.

Carnet (fact_964a5dc0666f, 2026-10-30) : 6 h 20 de rôles, dont 5 h d'arrêts ; pour savoir pourquoi, il a fallu lire
`~/.hermes/logs/agent.log` à la main (un appel unique de 20 min sur t6, des compactions de 100 à 145 s, des lectures de
50 ko). Le rapport le dit désormais. Une seule inférence à la fois sur la carte (bail exclusif) : la fenêtre de temps
de l'intervention suffit à attribuer les lignes. Mesuré dans le journal, jamais déclaré par le modèle.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

JOURNAL = Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes"))) / "logs" / "agent.log"
LECTURE_MAX = 8 * 1024 * 1024
_HORODATAGE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ ")
_APPEL = re.compile(r"API call #\d+: .*? in=(\d+) out=(\d+) .*?latency=([\d.]+)s")
_COMPACTION = re.compile(r'compression attempt telemetry: .*?"aux_call_duration_ms":\s*(\d+)')
_OUTIL = re.compile(r"tool_executor: (?:tool \w+ completed|Tool \w+ returned error)")


def du_journal(debut: float, fin: float, *, journal: Path | None = None) -> dict[str, Any]:
    """Les comptes de `[debut, fin]` (secondes epoch, heure locale du journal) ; `{}` si le journal manque."""
    chemin = journal or JOURNAL
    try:
        with chemin.open("rb") as f:
            f.seek(max(0, chemin.stat().st_size - LECTURE_MAX))
            lignes = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return {}
    c = {"appels": 0, "jetons_entree": 0, "jetons_sortie": 0, "inference_s": 0.0, "appel_max_s": 0.0,
         "compactions": 0, "compaction_s": 0.0, "outils": 0}
    for ligne in lignes:
        m = _HORODATAGE.match(ligne)
        if not m:
            continue
        quand = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
        if quand < debut or quand > fin:
            continue
        if a := _APPEL.search(ligne):
            c["appels"] += 1
            c["jetons_entree"] += int(a.group(1))
            c["jetons_sortie"] += int(a.group(2))
            c["inference_s"] += float(a.group(3))
            c["appel_max_s"] = max(c["appel_max_s"], float(a.group(3)))
        elif k := _COMPACTION.search(ligne):
            c["compactions"] += 1
            c["compaction_s"] += int(k.group(1)) / 1000
        elif _OUTIL.search(ligne):
            c["outils"] += 1
    c["inference_s"], c["compaction_s"] = round(c["inference_s"], 1), round(c["compaction_s"], 1)
    if c["inference_s"]:
        c["jetons_sortie_par_s"] = round(c["jetons_sortie"] / c["inference_s"], 1)
    return c
