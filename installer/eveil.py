"""Windows : pas de mise en veille pendant une installation ou un téléchargement. L'écran, lui, peut s'éteindre.

La demande vaut pour le fil qui la fait et disparaît avec lui : un programme tué ne laisse pas le PC éveillé."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

CONTINU, SYSTEME = 0x80000000, 0x00000001


def _windows(etat: int) -> None:
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(etat))  # type: ignore[attr-defined]


@contextmanager
def eveille(demander: Optional[Callable[[int], None]] = None) -> Iterator[None]:
    demander = demander or (_windows if sys.platform == "win32" else (lambda etat: None))
    demander(CONTINU | SYSTEME)
    try:
        yield
    finally:
        demander(CONTINU)
