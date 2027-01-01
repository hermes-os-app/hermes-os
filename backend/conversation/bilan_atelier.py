"""Ce que l'agent peut réellement faire ici, mesuré avant qu'il ne commence.

Le 1er novembre, l'absence de réseau s'est découverte quarante minutes après le début
du travail. Chaque ligne vient d'une mesure de la machine, jamais du réglage seul : le
réglage disait « machine » pendant que l'agent tournait dans Docker.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _ligne(cle: str, ok: bool, libelle: str, detail: str = "") -> dict[str, Any]:
    return {"cle": cle, "ok": ok, "libelle": libelle, "detail": detail}


def _docker_repond() -> bool:
    try:
        return subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True,
                              timeout=8, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _image_presente(image: str) -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True,
                              timeout=8, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def bilan(racine: str, mode: str) -> dict[str, Any]:
    from config.hooks import terminal_isole as isole

    lignes: list[dict[str, Any]] = []
    dossier = Path(racine) if racine else None
    if dossier is None or not dossier.is_dir():
        lignes.append(_ligne("dossier", False, "Dossier du projet", "introuvable"))
    else:
        libre = shutil.disk_usage(dossier).free / 1024 ** 3
        ecriture = os.access(dossier, os.W_OK)
        lignes.append(_ligne("dossier", ecriture and libre > 1, "Dossier du projet",
                             f"{'écriture possible' if ecriture else 'lecture seule'}, {libre:.0f} Gio libres"))
    if mode == "local_aegis":
        lignes.append(_ligne("terminal", True, "Terminal", "sur la machine, commandes sous ton accord"))
        for outil in ("git", "node", "npm", "python3"):
            lignes.append(_ligne(outil, shutil.which(outil) is not None, outil,
                                 "disponible" if shutil.which(outil) else "absent de la machine"))
        lignes.append(_ligne("reseau", True, "Réseau", "celui de la machine"))
    else:
        docker = _docker_repond()
        lignes.append(_ligne("terminal", docker, "Terminal",
                             "conteneur Docker" if docker else "Docker ne répond pas : l'agent n'a pas de terminal"))
        if docker:
            filtre = isole.reseau_filtre_pret()
            lignes.append(_ligne("reseau", filtre, "Réseau",
                                 "paquets autorisés par le proxy" if filtre
                                 else "proxy arrêté : ni npm ni pip dans le conteneur"))
            lignes.append(_ligne("portee", True, "Fichiers visibles",
                                 "le dossier du projet seulement, ni Obsidian ni tes autres projets"))
    return {"mode": mode, "lignes": lignes, "pret": all(l["ok"] for l in lignes)}


def pour_l_agent(rapport: dict[str, Any]) -> str:
    """Les seuls écarts, pour l'amorce : l'agent n'a pas à les redécouvrir."""
    manques = [f"{l['libelle']} : {l['detail']}" for l in rapport.get("lignes", []) if not l["ok"]]
    return f" Bilan mesuré de ton atelier, à dire à l'opérateur s'il gêne sa demande : {' ; '.join(manques)}." if manques else ""
