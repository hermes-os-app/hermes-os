"""Rendre la mémoire de ce qui ne sert plus dans le backend (2026-12-25).

Trois choses y restaient sans jamais être rendues : les modèles de voix chargés à la première écoute (Whisper, Pocket TTS),
la session d'agent d'une conversation quittée — sa purge n'avait lieu qu'à l'ouverture d'une autre — et les pages que
glibc garde après un `free`. Une passe par minute, et rien pendant une conversation avec Jarvis : recharger Whisper au
milieu d'un échange s'entendrait.
"""
from __future__ import annotations

import asyncio
import ctypes
import gc
import itertools
import logging
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

PERIODE_S = 60.0
#: Le délai de llama-server : ce qui sert à la même conversation s'endort en même temps.
DELAI_S = 600.0
#: Sans rien à fermer, les pages se rendent quand même toutes les dix passes.
PAGES_TOUTES_LES = 10

_verrou = threading.Lock()
_paresseux: dict[str, tuple[float, Callable[[], None]]] = {}
_tache: Optional[asyncio.Task] = None


def toucher(nom: str, rendre: Callable[[], None]) -> None:
    """« Je viens de servir. » `rendre` oublie la référence ; un appel en cours garde la sienne, donc finit normalement."""
    with _verrou:
        _paresseux[nom] = (time.monotonic(), rendre)


def rendre_les_inactifs(*, maintenant: Optional[float] = None, delai: float = DELAI_S) -> list[str]:
    from backend.embeddings.client import voix_ouverte

    if voix_ouverte():
        return []
    maintenant = time.monotonic() if maintenant is None else maintenant
    with _verrou:
        noms = [n for n, (vu, _) in _paresseux.items() if maintenant - vu >= delai]
        partis = [(n, _paresseux.pop(n)[1]) for n in noms]
    for nom, rendre in partis:
        rendre()
        logger.info("modèle %s rendu : inactif depuis %.0f s", nom, delai)
    return noms


def rendre_les_pages() -> None:
    """glibc garde les pages libérées de chaque fil : le backend en a une soixantaine."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError, TypeError):  # musl, macOS, Windows : rien à rendre par ce chemin
        pass


async def passe(numero: int = 1) -> None:
    from backend.ral.adapters.sessions_de_mission import balayer_les_sessions

    fermees = await balayer_les_sessions()
    rendus = await asyncio.to_thread(rendre_les_inactifs)
    if fermees or rendus or numero % PAGES_TOUTES_LES == 0:
        await asyncio.to_thread(rendre_les_pages)


async def boucle() -> None:
    for numero in itertools.count(1):
        await asyncio.sleep(PERIODE_S)
        try:
            await passe(numero)
        except Exception:  # noqa: BLE001 — une passe ratée n'arrête pas le ménage
            logger.warning("ménage de la mémoire en échec", exc_info=True)


def demarrer() -> asyncio.Task:
    global _tache
    if _tache is None or _tache.done():
        _tache = asyncio.get_running_loop().create_task(boucle(), name="menage-memoire")
    return _tache


async def arreter() -> None:
    global _tache
    if _tache is not None:
        _tache.cancel()
        await asyncio.gather(_tache, return_exceptions=True)
        _tache = None
