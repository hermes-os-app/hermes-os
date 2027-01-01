"""Graphify : la carte du coffre et des projets, que l'agent interroge au lieu de tout relire.

Rien n'est écrit dans le coffre ni dans un projet : chaque carte vit avec les données de Hermes OS. Elle se refait à la demande quand
elle a plus de trente minutes, sans modèle ni programme qui tourne entre-temps. L'agent y accède par `carte.chercher`
(`backend/mcp_server/cockpit.py`), sans schéma d'outil de plus dans son contexte.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from backend.installation.commandes import SANS_FENETRE, InstallationEchouee, executer

VERSION = "0.9.112"
FRAICHE_S = 30 * 60
_verrou = threading.Lock()


def _venv() -> Path:
    from backend.core.etat import racine

    return racine() / "graphify-venv"


def programme() -> Optional[Path]:
    livre = _venv() / ("Scripts/graphify.exe" if os.name == "nt" else "bin/graphify")
    if livre.is_file():
        return livre
    trouve = shutil.which("graphify")
    return Path(trouve) if trouve else None


def installer(noter: Callable[[str], None], avancer: Callable[[int, int], None] = lambda a, b: None) -> None:
    venv = _venv()
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    noter("Installation de Graphify")
    executer([sys.executable, "-m", "venv", "--clear", str(venv)], noter)
    executer([str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-input", f"graphifyy=={VERSION}"], noter)


def cibles() -> dict[str, Path]:
    """Le coffre de Hermes OS, ceux que l'utilisateur a reliés, et ses projets."""
    from backend.knowledge.vaults import RegistreVaults
    from backend.projects.espace import racine_des_projets

    registre = RegistreVaults()
    trouvees = {"coffre": registre.hermes().racine}
    trouvees |= {v.nom: v.racine for v in registre.personnels() if v.actif}
    projets = racine_des_projets()
    if projets.is_dir():
        trouvees |= {p.name: p for p in sorted(projets.iterdir()) if p.is_dir() and not p.name.startswith(".") and p.name not in trouvees}
    return {nom: p for nom, p in trouvees.items() if p.is_dir()}


def _sortie(nom: str) -> Path:
    from backend.core.etat import racine

    return racine() / "graphify" / (re.sub(r"[^\w-]+", "-", nom).strip("-") or "carte")


def _lancer(mots: list[str], cwd: Path, sortie: Path, delai: float) -> str:
    prog = programme()
    if prog is None:
        raise InstallationEchouee("Graphify n'est pas installé : Garde, Services, « État de l'installation »")
    # PYTHONSAFEPATH : Graphify se relance par `python -m` depuis le dossier cartographié ; sans lui, un `graphify.py` ou un `json.py`
    # posé dans un projet s'exécutait hors de tout bac à sable (mesuré le 2026-12-31).
    env = {**os.environ, "GRAPHIFY_OUT": str(sortie), "GRAPHIFY_NO_TIPS": "1", "GRAPHIFY_NO_CTA": "1", "PYTHONUTF8": "1", "PYTHONSAFEPATH": "1"}
    try:
        r = subprocess.run([str(prog), *mots], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=delai, stdin=subprocess.DEVNULL, creationflags=SANS_FENETRE)
    except subprocess.TimeoutExpired as exc:
        raise InstallationEchouee(f"Graphify n'a pas fini en {delai:.0f} s") from exc
    if r.returncode not in (0, 3):  # 3 : nom ambigu, les candidats sont dans la réponse
        raise InstallationEchouee((r.stderr or r.stdout).strip()[-400:])
    return r.stdout.strip() or r.stderr.strip()


def tenir_a_jour(nom: str, dossier: Path) -> Path:
    graphe = _sortie(nom) / "graph.json"
    with _verrou:
        if not graphe.is_file() or time.time() - graphe.stat().st_mtime > FRAICHE_S:
            graphe.parent.mkdir(parents=True, exist_ok=True)
            _lancer(["update", "."], dossier, graphe.parent, 180)
            if graphe.is_file():
                os.utime(graphe)  # rien de neuf : la carte est quand même fraîche
    if not graphe.is_file():
        raise InstallationEchouee(f"« {nom} » ne contient encore rien à cartographier")
    return graphe


def chercher(question: str, cible: str = "coffre") -> dict:
    connues = cibles()
    if cible not in connues:
        raise KeyError(f"« {cible} » inconnu ; possibles : {', '.join(connues) or 'aucun'}")
    graphe = tenir_a_jour(cible, connues[cible])
    return {"cible": cible, "dossier": str(connues[cible]),
            "reponse": _lancer(["query", question, "--budget", "1200", "--graph", str(graphe)], connues[cible], graphe.parent, 60)}
