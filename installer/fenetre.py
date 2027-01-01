"""Windows : Hermes OS dans sa propre fenêtre, sans onglets ni barre d'adresse, comme `hermes-os-session` le fait sous Linux.

    outils\\python\\pythonw.exe -m installer.fenetre      # ce que lancent les raccourcis

Edge est présent sur tout Windows 11 et sait ouvrir une page en application (`--app`). Rien de plus à livrer ni à mettre à jour,
là où une coquille à nous demanderait un second programme signé. Sans Edge, Chrome ni Brave, la page s'ouvre dans le navigateur habituel.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

from .windows import ADRESSE, DOSSIER_TACHES, SERVICES, attendre

#: Un profil à part : la fenêtre a son bouton dans la barre des tâches, et ne partage ni onglets ni extensions avec le navigateur.
PROFIL = "fenetre"
ATTENTE_S = 90.0
_NAVIGATEURS = (("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"), ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
                ("LOCALAPPDATA", r"Microsoft\Edge\Application\msedge.exe"), ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
                ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"), ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
                # Certains Windows allégés arrivent sans Edge : la page s'y ouvrait en simple onglet (2027-01-01).
                ("ProgramFiles", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
                ("ProgramFiles(x86)", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
                ("LOCALAPPDATA", r"BraveSoftware\Brave-Browser\Application\brave.exe"))


def navigateur(environ: Optional[dict[str, str]] = None) -> Optional[Path]:
    env = os.environ if environ is None else environ
    for variable, chemin in _NAVIGATEURS:
        if env.get(variable):
            programme = Path(env[variable], *chemin.split("\\"))
            if programme.is_file():
                return programme
    return None


def ecran() -> tuple[int, int]:
    """Taille de l'écran principal, dans l'unité qu'attend le navigateur (celle d'un programme qui ignore la mise à l'échelle)."""
    import ctypes

    mesurer = ctypes.windll.user32.GetSystemMetrics  # type: ignore[attr-defined]
    return mesurer(0), mesurer(1)


def commande(programme: Path, donnees: Path, taille_ecran: tuple[int, int]) -> list[str]:
    # Le mode sombre donne une barre de titre sombre : sans lui, elle est blanche au-dessus du cockpit.
    args = [str(programme), f"--app={ADRESSE}", f"--user-data-dir={donnees / PROFIL}", "--no-first-run", "--no-default-browser-check",
            "--force-dark-mode"]
    if not (donnees / PROFIL).exists():  # ensuite, la fenêtre se souvient de la place que l'utilisateur lui a donnée
        large, haut = min(1440, taille_ecran[0] * 92 // 100), min(900, taille_ecran[1] * 86 // 100)
        args += [f"--window-size={large},{haut}", f"--window-position={(taille_ecran[0] - large) // 2},{(taille_ecran[1] - haut) // 3}"]
    return args


def ouvrir(lancer: Callable[..., object] = subprocess.Popen) -> None:
    programme = navigateur()
    if programme is None:
        os.startfile(ADRESSE)  # type: ignore[attr-defined]
        return
    # Sans sorties héritées : l'installeur attend la fermeture des siennes, et attendrait celle de la fenêtre.
    lancer(commande(programme, Path(os.environ["LOCALAPPDATA"], "HermesOS"), ecran()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
           stderr=subprocess.DEVNULL)


def icone(racine: Path, lancer: Callable[..., object] = subprocess.Popen) -> None:
    """L'icône près de l'horloge, dès la fin de l'installation : sans elle, « ton premier modèle est prêt » attendrait la prochaine session."""
    if os.name != "nt":
        return
    lancer(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File",
            str(racine / "packaging" / "windows" / "icone.ps1")], cwd=racine, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
           stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def principal() -> int:
    for service in SERVICES:
        subprocess.run(["schtasks", "/run", "/tn", f"{DOSSIER_TACHES}{service}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    attendre(delai=ATTENTE_S)  # une page d'erreur ne se recharge pas seule ; au-delà, elle dit au moins que rien ne répond
    ouvrir()
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
