"""Quel tour d'agent travaille pour quelle mission, pour pouvoir l'arrêter.

Le 2026-12-30, une mission annulée depuis son écran a gardé son agent : le statut disait `cancelled`, la carte est restée à
99 % et le bail tenu, jusqu'à un redémarrage du backend. L'Atelier et Jarvis arrêtaient déjà leurs agents, parce que la
clé de leurs sessions porte leur nom ; celle d'une mission ordinaire porte son **projet**, que d'autres missions
partagent. On note donc ici qui tourne sur quelle session, au lieu de le déduire de la clé.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager

logger = logging.getLogger("hermes_os.execution.tours_de_mission")

#: Une session met jusqu'à une minute à s'ouvrir : annulée pendant ce temps, une mission n'a encore rien à interrompre.
PERIODE_S = 3.0
DELAI_S = 120.0

_verrou = threading.Lock()
#: (mission, clé de session), dans l'ordre d'arrivée : une session ne sert qu'un tour à la fois, le premier la tient.
_tours: list[tuple[str, str]] = []
_arrets: set[asyncio.Task] = set()


@contextmanager
def tour_de(mission_id: str, cle: str) -> Iterator[None]:
    marque = (mission_id, cle)
    if not mission_id:
        yield
        return
    with _verrou:
        _tours.append(marque)
    try:
        yield
    finally:
        with _verrou:
            _tours.remove(marque)


def _cles_de(mission_id: str) -> tuple[bool, list[str]]:
    """La mission a-t-elle un tour, et les sessions qu'elle tient. Celle qui attend derrière une autre mission n'en tient
    aucune : l'interrompre couperait le travail de l'autre."""
    with _verrou:
        tours = list(_tours)
    tenues: dict[str, str] = {}
    for mission, cle in tours:
        tenues.setdefault(cle, mission)
    return any(m == mission_id for m, _ in tours), [c for c, m in tenues.items() if m == mission_id]


async def interrompre(mission_id: str, *, periode_s: float = PERIODE_S, delai_s: float = DELAI_S) -> bool:
    """Redemande l'arrêt jusqu'à ce que la mission n'ait plus de tour. Rend `False` si l'agent travaille encore au bout du
    délai : `session/cancel` ne répond pas, seule la fin du tour prouve l'arrêt."""
    from backend.ral.adapters.sessions_de_mission import registre

    fin = asyncio.get_running_loop().time() + delai_s
    while True:
        vivant, cles = _cles_de(mission_id)
        if not vivant:
            return True
        if asyncio.get_running_loop().time() >= fin:
            logger.warning("mission %s annulée, son agent travaille encore après %.0f s", mission_id, delai_s)
            return False
        for cle in cles:
            try:
                await registre().interrompre(cle)
            except Exception:  # noqa: BLE001 — l'essai suivant reste possible
                logger.warning("session %s non interrompue", cle, exc_info=True)
        await asyncio.sleep(periode_s)


def interrompre_en_fond(mission_id: str) -> None:
    """Sans attendre : l'écran a sa réponse tout de suite, l'agent s'arrête derrière."""
    tache = asyncio.get_running_loop().create_task(interrompre(mission_id))
    _arrets.add(tache)
    tache.add_done_callback(_arrets.discard)
