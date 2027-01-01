"""Ce que l'installeur sait du système hôte. Bibliothèque standard seule : il tourne avant que `.venv` n'existe."""
from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from .langue import langue, tr

RACINE = Path(__file__).resolve().parents[1]
WINDOWS = "Windows"


def python_du_venv(racine: Path = RACINE, systeme: Optional[str] = None) -> Path:
    """`Scripts\\python.exe` sous Windows, `bin/python` ailleurs."""
    windows = (systeme or platform.system()) == WINDOWS
    return racine / ".venv" / ("Scripts/python.exe" if windows else "bin/python")


# ── Installer un paquet manquant : la commande, jamais son exécution ───────

#: Les mêmes prérequis, sous le nom que leur donne chaque gestionnaire.
_PAQUETS: dict[str, tuple[str, dict[str, str]]] = {
    "pacman": ("sudo pacman -S --needed {}", {"python": "python", "venv": "python", "node": "nodejs", "npm": "npm", "git": "git"}),
    "apt": ("sudo apt install {}", {"python": "python3", "venv": "python3-venv", "node": "nodejs", "npm": "npm", "git": "git"}),
    "dnf": ("sudo dnf install {}", {"python": "python3", "venv": "python3", "node": "nodejs", "npm": "nodejs-npm", "git": "git"}),
    "zypper": ("sudo zypper install {}", {"python": "python3", "venv": "python3", "node": "nodejs", "npm": "npm", "git": "git"}),
    "winget": ("winget install --exact --id {}", {"python": "Python.Python.3.13", "venv": "Python.Python.3.13",
                                                 "node": "OpenJS.NodeJS.LTS", "npm": "OpenJS.NodeJS.LTS", "git": "Git.Git"}),
}
#: Si aucun gestionnaire connu n'est là : le site officiel, plutôt qu'une commande qui échouera.
_SITES = {"python": "https://www.python.org/downloads/", "venv": "https://www.python.org/downloads/",
          "node": "https://nodejs.org/", "npm": "https://nodejs.org/", "git": "https://git-scm.com/downloads"}


def gestionnaire(trouver: Callable[[str], Optional[str]] = shutil.which) -> str:
    return next((nom for nom, exe in (("pacman", "pacman"), ("apt", "apt-get"), ("dnf", "dnf"), ("zypper", "zypper"),
                                      ("winget", "winget")) if trouver(exe)), "")


def commande_pour(prerequis: str, gestion: str) -> str:
    if gestion not in _PAQUETS:
        return f"installer depuis {_SITES[prerequis]}"
    modele, noms = _PAQUETS[gestion]
    return modele.format(noms[prerequis])


# ── Agir ───────────────────────────────────────────────────────────────────

class EtapeEchouee(RuntimeError):
    """Une étape a échoué : la suite n'aurait pas de sens. Le message dit quoi faire."""


@dataclass
class Execution:
    """Tout ce que l'installeur lance ou demande passe ici : un essai à blanc ne peut donc rien oublier."""

    a_blanc: bool = False
    oui: bool = False
    racine: Path = RACINE
    systeme: str = field(default_factory=platform.system)
    lancer_processus: Callable[..., "subprocess.CompletedProcess[str]"] = subprocess.run
    lire_reponse: Callable[[str], str] = input
    interactif: Callable[[], bool] = lambda: sys.stdin.isatty()

    @property
    def windows(self) -> bool:
        return self.systeme == WINDOWS

    @property
    def python(self) -> Path:
        return python_du_venv(self.racine, self.systeme)

    def dire(self, texte: str = "") -> None:
        print(tr(texte), flush=True)

    def lancer(self, commande: Sequence[str | Path], *, env: Optional[Mapping[str, str]] = None, echec: str = "",
               cwd: Optional[Path] = None) -> int:
        """Lance dans la racine du dépôt (ou `cwd`), sortie visible. `echec` : ce qui s'affiche, et l'étape s'arrête."""
        mots = [str(m) for m in commande]
        self.dire(("  à blanc : " if self.a_blanc else "  $ ") + shlex.join(mots))
        if self.a_blanc:
            return 0
        # Windows : CreateProcess ne cherche pas `npm.cmd` quand on lui dit `npm`.
        mots[0] = shutil.which(mots[0]) or mots[0]
        try:
            # PYTHONUTF8 : sous Windows le diagnostic, redirigé, écrirait en cp1252 et tomberait sur sa première flèche.
            code = self.lancer_processus(mots, cwd=cwd or self.racine, env={**os.environ, "PYTHONUTF8": "1", **(env or {})}).returncode
        except OSError as erreur:
            self.dire(f"  {erreur}")
            code = 127
        if code and echec:
            raise EtapeEchouee(echec)
        return code

    def demander(self, question: str, *, oui_vaut: bool = True, defaut: bool = False) -> bool:
        """`--oui` répond oui, sauf quand `oui_vaut` est faux : un téléchargement ou une suppression se confirme toujours.
        `defaut` : ce que vaut Entrée."""
        if self.a_blanc:
            self.dire(f"  à blanc, question posée : {question}")
            return False
        if self.oui and oui_vaut:
            return True
        # Sous Windows, une entrée vide (NUL) se fait passer pour un terminal : essai n° 7 du 2026-12-23, arrêté sur EOFError.
        if os.environ.get("HERMES_PAQUET_SUIVI") or not self.interactif():
            return False
        try:
            o = "o" if langue() == "fr" else "y"
            reponse = self.lire_reponse(f"{tr(question)} [{f'{o.upper()}/n' if defaut else f'{o}/N'}] ").strip().lower()
            return reponse in ("o", "oui", "y", "yes") or (defaut and not reponse)
        except EOFError:
            return False
