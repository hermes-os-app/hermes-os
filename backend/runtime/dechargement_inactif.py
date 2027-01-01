"""Décharger llama-server quand plus personne ne s'en sert.

Ollama rend la VRAM de lui-même (`keep_alive`, 10 min ici) ; llama-server,
lui, garde son modèle jusqu'à ce qu'on l'arrête. Rien ne l'arrêtait : un
modèle chargé par un tour de chat restait en carte toute la nuit — mesuré
le 2026-10-09, Ornith encore en carte à 01 h 18 pour un tour annulé à 23 h 44,
derrière un bail que plus aucun tour ne tenait.

La règle : aucun bail llama.cpp actif, et rien accordé ni rendu depuis
`HERMES_LLAMACPP_INACTIVITE_S` (600 s par défaut, comme Ollama ; `0` pour
ne jamais décharger). Un bail vivant suffit à tout empêcher : une mission
qui réfléchit dix minutes sans rendre la main n'est pas inactive, elle
tient son bail. Le compte part aussi du moment où ce modèle a été vu
chargé, pour qu'un pré-chargement (`prechauffage.py`, sans bail) ne soit
pas déchargé à l'instant sous prétexte que le dernier bail est ancien.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

DELAI_PAR_DEFAUT_S = 600.0
SONDAGE_S = 30.0

_tache: Optional[asyncio.Task] = None


def delai_s() -> float:
    try:
        return max(0.0, float(os.environ.get("HERMES_LLAMACPP_INACTIVITE_S", DELAI_PAR_DEFAUT_S)))
    except ValueError:
        return DELAI_PAR_DEFAUT_S


class Surveillant:
    """Une passe = une décision ; la boucle ne fait que la répéter."""

    def __init__(self, ordo: Any, manager: Any, *, delai: float,
                 horloge: Callable[[], float] = time.monotonic) -> None:
        self._ordo = ordo
        self._manager = manager
        self._delai = delai
        self._horloge = horloge
        self._vu: Optional[tuple[str, float]] = None  # (tag, vu chargé depuis)

    async def passe(self) -> Optional[str]:
        """Rend le tag déchargé, ou `None`."""
        profil = self._manager.current_profile
        if profil is None:
            self._vu = None
            return None
        maintenant = self._horloge()
        if self._vu is None or self._vu[0] != profil.tag:
            self._vu = (profil.tag, maintenant)
        inactif = self._ordo.llama_server_inactif_depuis_s()
        if inactif is None:
            return None
        inactif = min(inactif, maintenant - self._vu[1])
        if inactif < self._delai:
            return None
        # Relu juste avant l'arrêt (§9.1) : un tour qui vient d'obtenir son
        # bail ne doit pas perdre son modèle sous lui.
        if self._ordo.llama_server_inactif_depuis_s() is None:
            return None
        logger.info("déchargement de %s : inactif depuis %.0f s (seuil %.0f s)",
                    profil.tag, inactif, self._delai)
        await self._manager.stop()
        self._vu = None
        try:
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish("model.unloaded", {
                "model": profil.tag, "runtime": "llamacpp",
                "raison": f"inactif depuis {int(inactif)} s"})
        except Exception:  # noqa: BLE001 — l'événement accompagne, il ne décide pas
            logger.debug("événement de déchargement non publié", exc_info=True)
        return profil.tag


async def boucle(surveillant: Surveillant) -> None:
    while True:
        await asyncio.sleep(SONDAGE_S)
        try:
            await surveillant.passe()
        except Exception:  # noqa: BLE001 — une passe ratée n'arrête pas la surveillance
            logger.warning("passe de déchargement après inactivité en échec", exc_info=True)


def demarrer() -> Optional[asyncio.Task]:
    global _tache
    delai = delai_s()
    if delai <= 0:
        logger.info("déchargement de llama-server après inactivité désactivé")
        return None
    from backend.runtime.execution_lease import get_execution_scheduler
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    if _tache is None or _tache.done():
        surveillant = Surveillant(get_execution_scheduler(), get_llamacpp_server_manager(),
                                  delai=delai)
        _tache = asyncio.get_running_loop().create_task(boucle(surveillant),
                                                        name="dechargement-inactif")
    return _tache


async def arreter() -> None:
    global _tache
    if _tache is not None:
        _tache.cancel()
        try:
            await _tache
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        _tache = None
