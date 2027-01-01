"""Ce qu'un rôle a réellement fait : les appels d'outils de sa mission, lus dans le journal d'exécution.

Un verdict ne dit pas comment il a été obtenu. Rejeu fact_5fc1b42e3c38 (2026-10-22) : une revue d'interface avait rendu
son verdict sans ouvrir la page (0 appel), une autre relu 40 453 caractères que son prompt contenait déjà ; ni l'une ni
l'autre ne se voyait dans le rapport du travail. Ces comptes sont mesurés sur le journal, jamais déclarés par le modèle
(CLAUDE.md : « ne jamais croire un succès sur parole »).
"""
from __future__ import annotations

import collections
import logging
from typing import Any

logger = logging.getLogger("hermes_os.factory.activite")

#: Les outils qui ouvrent ou cherchent dans le workspace : un relecteur qui conclut doit en avoir appelé au moins un,
#: sauf si son prompt contient déjà le diff entier.
OUTILS_DE_LECTURE = ("read_file", "search_files", "terminal", "process", "skill_view")


def de_la_mission(mission_id: str) -> dict[str, Any]:
    """`{"appels", "echecs", "lectures", "outils"}`, ou `{}` si le journal ne répond pas (dit, jamais inventé)."""
    if not mission_id:
        return {}
    try:
        from backend.runs.journal_execution import journal
        from backend.runs.projection import projeter

        projection = projeter(mission_id)
        entrees = journal().lire(projection["id"] if projection else mission_id, limite=5000)
    except Exception:  # noqa: BLE001 — une trace manquante n'arrête jamais un rôle
        logger.debug("journal d'exécution illisible pour %s", mission_id, exc_info=True)
        return {}
    noms = [(e.get("donnees") or {}).get("name") for e in entrees
            if e.get("genre") == "outil" and e.get("type") == "agent.tool.started"]
    noms = [n for n in noms if n]
    echecs = sum(1 for e in entrees
                 if e.get("genre") == "outil" and e.get("type") == "agent.tool.completed"
                 and (e.get("donnees") or {}).get("status") == "failed")
    compte = collections.Counter(noms)
    return {"appels": len(noms), "echecs": echecs,
            "lectures": sum(n for o, n in compte.items() if o in OUTILS_DE_LECTURE),
            "outils": dict(compte.most_common(12))}
