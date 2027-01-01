"""Les événements publiés par la Software Factory (déclarés dans `event_wiring`)."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

FACTORY_EVENTS = {
    "travail_cree": "factory.travail.cree",
    "transition": "factory.travail.transition",
    "role_demarre": "factory.role.demarre",
    "role_termine": "factory.role.termine",
    "decision": "factory.travail.decision",
    "travail_supprime": "factory.travail.supprime",
    # Dépôt existant (Factory v4, A4/E2) : la branche du travail fusionnée ou refusée au clic de l'opérateur.
    "travail_fusion": "factory.travail.fusion",
    "travail_refuse": "factory.travail.refuse",
    # H1 : pause et rapport d'étape à 2 × l'estimation, au plus tard à 4 h.
    "rapport_etape": "factory.travail.rapport_etape",
    "strategie": "factory.travail.strategie",
    "file": "factory.travail.file",
    # Publiés par l'orchestrateur sans avoir jamais été déclarés : `FACTORY_EVENTS[nom]` levait un KeyError, que le
    # `except` de `publier` avalait. L'écart de modèle (`ecart_modele`) ne parvenait donc à personne depuis sa création.
    "ecart_modele": "factory.role.ecart_modele",
    "panne": "factory.role.panne",
    "bascule_fenetre": "factory.role.bascule_fenetre",
    "verdict_douteux": "factory.role.verdict_douteux",
    # Construction tâche par tâche (`Orchestrateur._construire_par_tache`).
    "tache_terminee": "factory.tache.terminee",
    "tache_a_reparer": "factory.tache.a_reparer",
    "gabarit": "factory.travail.gabarit",
    "revues_sans_verdict": "factory.travail.revues_sans_verdict",
    "repli_modele": "factory.role.repli_modele",
    "debit_effondre": "factory.machine.debit_effondre",
    "acceptation": "factory.acceptation.posee",
    "acceptation_jouee": "factory.acceptation.jouee",
    "acceptation_a_vide": "factory.acceptation.a_vide",
    "acceptation_corrigee": "factory.acceptation.corrigee",
    "analyse_statique": "factory.analyse.statique",
    "acceptation_retablie": "factory.acceptation.retablie",
    "acceptation_arbitree": "factory.acceptation.arbitree",
    "session_neuve": "factory.role.session_neuve",
    "socle_pose": "factory.socle.pose",
    "livrables_retablis": "factory.livrables.retablis",
    "construction_reprise": "factory.construction.reprise",
    # Revue par lot (`revue_par_lot` de factory_roles.yaml) : CODE_REVIEW relit le diff d'un lot de tâches.
    "lot_relu": "factory.lot.relu",
    # Factory v2 (2026-10-30) : recette choisie, plan refusé ou redécoupé, atelier préparé, échec classé.
    "recette": "factory.travail.recette",
    "plan_refuse": "factory.plan.refuse",
    "atelier": "factory.atelier.prepare",
    "echec_classe": "factory.echec.classe",
    "reparation_vide": "factory.reparation.vide",
}


def publier(nom: str, charge: dict[str, Any]) -> None:
    """Publier sur le hub ; ne lève jamais (une observation ne casse pas un travail)."""
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(FACTORY_EVENTS[nom], charge)
    except Exception:  # noqa: BLE001
        logger.debug("événement factory %s non publié", nom, exc_info=True)
