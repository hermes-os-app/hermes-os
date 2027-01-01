"""Ce qui suit une décision humaine sur une demande d'accord.

La file d'approbations (`security/approvals.py`) refuse délibérément de
**rejouer** une action : « the approval simply means the next identical
attempt is allowed through once ». C'est juste, et rien ici ne le
contredit. Mais encore faut-il qu'il **y ait** une prochaine tentative.

Jusqu'ici, accorder une demande venue d'une mission ne faisait rien : la
mission restait en pause, et il fallait encore trouver le bouton
« Reprendre » — qui, lui, valait accord sans rien vérifier. Après ce
module :

* **accordé** → l'exécution qui attendait est reprise ; sa reprise
  repasse par la porte Aegis et consomme l'accord — une fois ;
* **refusé** → l'exécution est arrêtée, avec la raison ;
* dans les deux cas, la décision entre dans le fil de l'exécution.

Une demande d'outil venue du hook de l'agent n'a rien à relancer : le
hook attend lui-même la décision et la lit (`config/hermes_agent_hooks/
aegis_gate.py`). Seule la trace est écrite.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("hermes_os.runs.suite_des_accords")


def _execution_de(demande: dict) -> tuple[str, str]:
    """`(genre, clé)` de l'exécution qui a déposé cette demande, ou `("", "")`.

    Lu sur ce que la porte a écrit elle-même (`requesting_agent =
    "mission:<id>"`, `task_id = "<clé>"` ou `"<clé>:<tâche>"`), jamais
    deviné depuis un chemin.
    """
    agent = str(demande.get("requesting_agent") or "")
    for genre in ("mission", "objectif", "factory"):  # « objectif » : demandes d'avant le retrait du moteur autonome
        if agent.startswith(f"{genre}:"):
            return genre, agent.split(":", 1)[1]
    tache = str(demande.get("task_id") or "")
    if tache:
        return "tache", tache.split(":", 1)[0]
    return "", ""


def apres_decision(demande: Optional[dict]) -> dict:
    """Publier la décision et donner suite. Rend ce qui a été fait."""
    if not demande:
        return {"suite": "aucune"}
    from backend.core.event_hub import get_event_hub
    from backend.runs.contexte_execution import objectif_de

    accorde = demande.get("status") == "approved"
    genre, cle = _execution_de(demande)
    mission_id = cle if genre in ("mission", "tache") else ""
    goal_id = cle if genre == "objectif" else objectif_de(mission_id)
    get_event_hub().publish("aegis.decision", {
        "approbation_id": demande.get("id"), "approved": accorde,
        "action_type": demande.get("action_type"), "target_path": demande.get("target_path"),
        "mission_id": mission_id, "goal_id": goal_id,
    })

    if demande.get("action_type") == "routine_agent":
        from backend.services import routines_agent

        return routines_agent.apres_accord(demande)
    if demande.get("action_type") == "amelioration_autonome":
        from backend.progres import cycle

        return cycle.apres_accord(demande)
    if demande.get("requesting_agent") == "hermes-os.stockage":
        from backend.stockage import gestes

        return gestes.apres_accord(demande)
    if genre == "mission":
        return _suite_mission(cle, accorde)
    if genre == "factory":
        # Le travail relit lui-même la file : la décision n'est pas
        # transmise, elle est lue là où Aegis l'a écrite.
        from backend.factory import service as factory_service

        return factory_service.apres_decision(cle)
    return {"suite": "trace", "accorde": accorde}


def _suite_mission(mission_id: str, accorde: bool) -> dict:
    from backend.mission import pilote
    from backend.mission import routes as mission_routes

    mission = mission_routes.get_mission_by_id(mission_id)
    if mission is None:
        return {"suite": "introuvable", "mission_id": mission_id}
    try:
        import asyncio

        asyncio.get_running_loop()
    except RuntimeError:
        return {"suite": "sans_boucle", "mission_id": mission_id}
    # La reprise elle-même tranche : accordé, elle consomme l'accord et
    # repart ; refusé, elle arrête la mission. Le même chemin que le bouton
    # « Reprendre », donc la même porte — aucune seconde décision ici.
    pilote.lancer(mission_id, lambda: mission_routes.resume_mission(mission_id))
    return {"suite": "reprise" if accorde else "arret", "mission_id": mission_id}


__all__ = ["apres_decision"]
