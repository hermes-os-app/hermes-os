"""Ce qui n'existe pas des deux côtés : les signaux, les verrous de fichier et les groupes de processus.

Un seul endroit, parce qu'un oubli ne se voit pas sur la machine de l'opérateur : `signal.SIGKILL` en valeur par défaut
d'une fonction, ou `import fcntl` en tête d'un module, empêchait le backend de démarrer sous Windows (2026-12-23), alors
que tous les tests passaient sous Linux. Gardé par `test_demarre_sans_posix.py`.
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
from typing import IO, Any

WINDOWS = os.name == "nt"

#: Windows ne connaît pas SIGKILL ; `os.kill` y termine le processus quel que soit le signal, sans lui demander.
SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)

#: Un enfant que l'on peut arrêter avec toute sa descendance. Sous Windows l'arbre se retrouve par `taskkill /T`, et sans
#: `CREATE_NO_WINDOW` chaque enfant d'un backend lancé par `pythonw` ouvrirait une console sur le bureau.
DETACHE: dict[str, Any] = {"creationflags": 0x08000000} if WINDOWS else {"start_new_session": True}


def tuer_arbre(pid: int, sig: int = SIGKILL) -> None:
    """Le processus et ses descendants. Sans effet s'il n'existe plus."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        return
    # À appeler avant `proc.terminate()` : une fois le parent mort, Windows ne sait plus rattacher ses enfants.
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        pass


def verrouiller(f: IO[Any]) -> None:
    """Verrou exclusif entre processus ; attend son tour."""
    try:
        import fcntl
    except ImportError:
        import msvcrt

        while True:
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.05)
    fcntl.flock(f, fcntl.LOCK_EX)


def deverrouiller(f: IO[Any]) -> None:
    try:
        import fcntl
    except ImportError:
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return
    fcntl.flock(f, fcntl.LOCK_UN)
