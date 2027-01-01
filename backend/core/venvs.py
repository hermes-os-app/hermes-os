"""L'interpréteur d'un environnement virtuel, selon le système qui l'a créé.

Quatre endroits l'écrivaient chacun à leur façon ; `hermes_agent_cli` ne connaissait que `bin/python`, et l'agent aurait
été introuvable sous Windows alors que son contrôle d'installation, lui, l'aurait trouvé (relevé le 2026-12-23)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def python_de(venv: Path) -> Path:
    return venv / "Scripts" / "python.exe" if os.name == "nt" else venv / "bin" / "python"


def venv_de_l_agent(racine: Path) -> Path:
    """L'environnement Python de Hermes Agent, dont le code est dans `racine` (`~/.hermes/hermes-agent`).

    Une installation ancienne l'a dans `racine/venv`. Depuis qu'il gère lui-même ses dépendances, l'agent le met dans
    `~/.hermes/installs/<clé>/environments/…` et note lequel sert dans `facts.json` (`pm/environments.py`). Hermes OS ne
    connaissait que le premier : sur une machine neuve l'agent s'installait, puis restait introuvable (essai Windows du
    2026-12-23). Relu à chaque appel : une mise à jour de l'agent en crée un autre.
    """
    ancien = racine / "venv"
    if python_de(ancien).is_file():
        return ancien
    cle = hashlib.sha256(str(racine.resolve()).encode("utf-8")).hexdigest()[:16]
    try:
        faits = json.loads((racine.parent / "installs" / cle / "facts.json").read_text(encoding="utf-8-sig"))
        trouve = Path(faits["packages"]["venv"]["environment"])
    except (OSError, ValueError, KeyError, TypeError):
        return ancien
    return trouve if python_de(trouve).is_file() else ancien


def python_de_l_agent(racine: Path) -> Path:
    return python_de(venv_de_l_agent(racine))
