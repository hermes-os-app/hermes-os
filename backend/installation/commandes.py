"""Lancer un programme d'installation depuis le backend : sa sortie dans le journal, son avancement lu sur le disque."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional

SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class InstallationEchouee(RuntimeError):
    pass


class AttenteUtilisateur(RuntimeError):
    """La suite est un geste de l'utilisateur (redémarrer, accepter une fenêtre) : ni réussi, ni en panne."""


class AttenteRedemarrage(AttenteUtilisateur):
    """Seul un redémarrage du PC manque : la file reprend cet élément d'elle-même après lui."""


def taille(dossier: Path) -> int:
    total = 0
    for racine, _, noms in os.walk(dossier, onerror=lambda e: None):
        for nom in noms:
            try:
                total += os.stat(os.path.join(racine, nom), follow_symlinks=False).st_size
            except OSError:  # renommé pendant la lecture
                pass
    return total


def executer(commande: list[str], noter: Callable[[str], None], *, dossier: str | Path = "", total: int = 0,
             avancer: Optional[Callable[[int, int], None]] = None, env: Optional[dict[str, str]] = None) -> None:
    from installer.systeme import RACINE
    from installer.windows import chemin_avec_outils

    environ = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "HERMES_LANGUE": "fr", **(env or {})}  # l'écran traduit lui-même, selon son lecteur
    environ["PATH"] = chemin_avec_outils(environ)
    fini = threading.Event()

    def mesurer() -> None:
        while not fini.wait(5):
            avancer(min(taille(Path(dossier)), total), total)  # type: ignore[misc]

    if dossier and total and avancer:
        threading.Thread(target=mesurer, daemon=True).start()
    dernieres: list[str] = []
    try:
        with subprocess.Popen(commande, cwd=RACINE, env=environ, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, creationflags=SANS_FENETRE) as p:
            assert p.stdout
            for brut in p.stdout:
                ligne = brut.decode("utf-8", errors="replace").split("\r")[-1].strip()
                if ligne:
                    dernieres = [*dernieres[-5:], ligne]
                    noter(ligne[:300])
    except OSError as exc:
        raise InstallationEchouee(f"{commande[0]} ne se lance pas : {exc}") from exc
    finally:
        fini.set()
    if p.returncode:
        raise InstallationEchouee(" ".join(dernieres)[-500:] or f"{commande[0]} a rendu {p.returncode}")


def winget(identifiant: str, noter: Callable[[str], None]) -> None:
    """Le gestionnaire de Windows : il prend le programme chez son éditeur et vérifie son empreinte."""
    import shutil

    if not shutil.which("winget"):
        raise AttenteUtilisateur("Windows n'a pas « winget » : mets à jour « Programme d'installation d'application » dans le Microsoft Store, puis réessaie")
    executer(["winget", "install", "--id", identifiant, "-e", "--source", "winget", "--accept-source-agreements",
              "--accept-package-agreements", "--disable-interactivity"], noter)
