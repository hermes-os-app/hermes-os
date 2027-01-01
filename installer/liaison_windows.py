"""Ce que `packaging/omarchy/install.sh` fait sous Linux et que Windows n'avait pas : relier Hermes Agent à Hermes OS.

Rejoué à chaque mise en route (`installer/paquet.py`), donc après une mise à jour aussi. Ajoute ce qui manque, ne remplace jamais un
réglage choisi. Tout vient d'une installation réelle corrigée à la main (RTX 3060 Ti, Windows 11, 2026-12-28).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Mapping, Optional

from .systeme import Execution

#: Une demande d'accord attend quatre minutes, puis l'action peut en prendre quatre : à 120 s, l'agent concluait à une panne.
DELAI_OUTIL_S = 500
BLOC_MCP = f'''
# Hermes OS : ses outils pour l'agent (config/hermes_agent_mcp.example.yaml).
mcp_servers:
  hermes-ollama:
    url: "http://127.0.0.1:8000/mcp"
    headers:
      Authorization: "Bearer ${{HERMES_OS_API_TOKEN}}"
    enabled: true
    timeout: {DELAI_OUTIL_S}
    connect_timeout: 60
'''


def environnement_de_l_agent(env: Mapping[str, str], accueil: Optional[Path] = None) -> dict[str, str]:
    """Ce que chaque service Windows reçoit en plus.

    `HERMES_HOME` : sans lui, une partie du code cherchait l'agent dans `AppData\\Local\\hermes` ; avec celui d'une ancienne installation,
    tout partait vers un dossier vide. `HERMES_CHAT_HARNAIS` : éteint, le Dialogue n'avait ni rappels, ni agenda, ni documents."""
    foyer, ajouts = (accueil or Path.home()) / ".hermes", {}
    actuel = env.get("HERMES_HOME", "").strip()
    if not (actuel and (Path(actuel) / "hermes-agent" / "cli.py").is_file()):
        ajouts["HERMES_HOME"] = str(foyer)
    if "HERMES_CHAT_HARNAIS" not in env:
        ajouts["HERMES_CHAT_HARNAIS"] = "1"
    return ajouts


def _ajouter(fichier: Path, texte: str) -> None:
    avant = fichier.read_text(encoding="utf-8") if fichier.is_file() else ""
    with os.fdopen(os.open(fichier, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8", newline="\n") as f:
        f.write(("" if not avant or avant.endswith("\n") else "\n") + texte)


def relier_l_agent(foyer: Path, jeton: str) -> list[str]:
    """Les outils de Hermes OS dans la configuration de l'agent, et le jeton qui les ouvre. Rend ce qui a été ajouté."""
    faits, conf, secrets = [], foyer / "config.yaml", foyer / ".env"
    if not foyer.is_dir():
        return faits
    texte = conf.read_text(encoding="utf-8") if conf.is_file() else ""
    if not re.search(r"(?m)^mcp_servers:", texte):
        _ajouter(conf, BLOC_MCP)
        faits.append("les outils de Hermes OS")
    elif court := re.search(r"(?m)^  hermes-ollama:[ \t]*\n(?:(?:    .*)?\n)*?    timeout: (120)[ \t]*$", texte):
        # 120 est la valeur de l'exemple livré, jamais un choix : une autre reste.
        conf.write_text(texte[:court.start(1)] + str(DELAI_OUTIL_S) + texte[court.end(1):], encoding="utf-8", newline="\n")
        faits.append("le temps de répondre à une demande d'accord")
    if not re.search(r"(?m)^HERMES_OS_API_TOKEN=\S", secrets.read_text(encoding="utf-8") if secrets.is_file() else ""):
        _ajouter(secrets, f"HERMES_OS_API_TOKEN={jeton}\n")
        faits.append("le jeton local")
    return faits


def completer_le_studio(python_du_studio: Path, source: Path) -> bool:
    """« Agrandir une image » compile son pilote au premier usage : le Python livré avec ComfyUI n'a ni en-têtes ni bibliothèques.

    Le nôtre les a, et ne sert que s'il est de la même version : sinon rien n'est copié."""
    cible = python_du_studio.parent
    if not python_du_studio.is_file() or ((cible / "Include" / "Python.h").is_file() and any((cible / "libs").glob("python3??.lib"))):
        return False
    ici, la = ({p.name.lower() for p in d.glob("python3??.dll")} for d in (source, cible))
    if not ici or ici != la or not (source / "include" / "Python.h").is_file():
        return False
    for depuis, vers in (("include", "Include"), ("libs", "libs")):
        shutil.copytree(source / depuis, cible / vers, dirs_exist_ok=True)
    return True


def relier(ex: Execution, *, accueil: Optional[Path] = None) -> None:
    from .windows import reglages_du_studio

    if ex.a_blanc:
        return
    # Créé par le code du backend, dans son environnement : `backend.security` a des dépendances que ce programme-ci n'a pas.
    lu = subprocess.run([str(ex.python), "-c", "from backend.security.jeton_api import jeton; print(jeton())"], cwd=ex.racine,
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if lu.returncode or not lu.stdout.strip():
        ex.dire("  Hermes Agent non relié : le jeton local ne se lit pas. Réessayer : menu Démarrer, Hermes OS, Réparer.")
    elif faits := relier_l_agent((accueil or Path.home()) / ".hermes", lu.stdout.strip().splitlines()[-1]):
        ex.dire(f"  Hermes Agent relié : {', '.join(faits)}")
    if (python := reglages_du_studio().get("HERMES_COMFYUI_PYTHON")) and completer_le_studio(Path(python), ex.racine / "outils" / "python"):
        ex.dire("  Studio : de quoi agrandir une image")
