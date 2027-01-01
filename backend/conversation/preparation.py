"""Préparer une conversation pendant que l'opérateur la lit ou commence à écrire (2026-12-23).

« Bonjour » attendait 76 s : 14 à démarrer l'agent, 20 à charger le modèle, 42 à relire les consignes. Rien de cela ne
dépend de la question. L'agent s'ouvre donc quand la conversation s'affiche, le modèle et son contexte de base dès la
première lettre.

Ce n'est qu'une avance : rien n'est choisi ici qui ne le serait pas à l'envoi (même décision de routage, même session),
et tout refus laisse le tour se dérouler comme avant. Les refus sont ceux du préchauffage : une spéculation ne coûte
jamais un travail réel.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

logger = logging.getLogger("hermes_os.conversation.preparation")

SOURCE = "assistant:preparation"
#: Un tour réel attend au plus cela la préparation du même modèle : c'est le travail qu'il ferait sinon lui-même.
ATTENTE_MAX_S = 90.0

_taches: dict[str, asyncio.Task] = {}
_modele: Optional[asyncio.Task] = None
_modele_vise = ""


async def ouvrir_l_agent(cle: str, espace: str) -> str:
    """Démarre la session d'agent de la conversation, une seule fois à la fois par conversation."""
    from backend.ral.adapters.sessions_de_mission import registre

    en_cours = _taches.get(cle)
    if en_cours is not None and not en_cours.done():
        return "en_cours"
    tache = asyncio.create_task(registre().preparer(cle, espace))
    _taches[cle] = tache
    tache.add_done_callback(lambda t: _finir(cle, t))
    return "lancee"


def _finir(cle: str, tache: asyncio.Task) -> None:
    _taches.pop(cle, None)
    if not tache.cancelled() and tache.exception() is not None:
        logger.info("session %s non préparée : %s", cle, tache.exception())


async def charger_le_modele(decision: Any, *, resource_manager: Any) -> str:
    """Lance le chargement et la lecture des consignes, si la carte est libre. Rend ce qui a été décidé."""
    global _modele, _modele_vise
    from backend.runtime.execution_lease import get_execution_scheduler

    if _modele is not None and not _modele.done():
        return "en_cours"
    tenant = get_execution_scheduler().llama_server_tenu()
    if tenant is not None:
        return f"carte tenue par {tenant.source}"
    try:
        if resource_manager is None or resource_manager.get_current_allocations():
            return "carte réservée par un travail en cours"
    except Exception:  # noqa: BLE001 - sans mesure, on refuse (A-15)
        return "occupation de la carte illisible"
    _modele_vise = str(decision.model)
    _modele = asyncio.create_task(_charger(decision))
    return "lancee"


async def _charger(decision: Any) -> None:
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager
    from backend.runtime.relais_agent import servir_sous_bail

    ordo = get_execution_scheduler()
    try:
        bail = await ordo.accorder_async(model=decision.model, num_ctx=decision.num_ctx, source=SOURCE, implicite=True,
                                         raison="ouverture d'une conversation", attente_s=0.0, si_refus="refuser")
    except BailRefuse as exc:
        logger.info("modèle non préparé : %s", exc)
        return
    try:
        await servir_sous_bail(bail, decision.model, int(decision.num_ctx or 0))
        manager = get_llamacpp_server_manager()
        profil = manager.current_profile
        if profil is not None and profil.tag == decision.model:
            await manager.base.devancer()
    except Exception:  # noqa: BLE001 - une avance ratée ne coûte que l'avance
        logger.info("modèle %s non préparé", decision.model, exc_info=True)
    finally:
        ordo.liberer(bail)


def en_cours(modele: str) -> bool:
    return _modele is not None and not _modele.done() and _modele_vise == modele


async def laisser_la_place(modele: str) -> None:
    """Avant un tour réel : finir la préparation du même modèle, abandonner celle d'un autre.

    Sans cela le tour, servi par un autre modèle, attendait dix secondes un bail tenu par une simple avance, puis
    rendait une erreur."""
    tache = _modele
    if tache is None or tache.done():
        return
    if _modele_vise != modele:
        tache.cancel()
    await asyncio.wait({tache}, timeout=ATTENTE_MAX_S)


def reset_pour_tests() -> None:
    global _modele, _modele_vise
    _taches.clear()
    _modele, _modele_vise = None, ""
