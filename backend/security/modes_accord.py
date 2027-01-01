"""Ce que l'assistant peut faire sans demander, conversation par conversation (2026-12-24).

Trois réglages, choisis par l'opérateur dans la barre de saisie ; le mode Plan (rien ne s'écrit) existe à part, parce
qu'il change les outils de l'agent et non seulement ses droits.

* `demander` : chaque modification de fichier attend un accord ;
* `modifier` : les fichiers du projet se modifient librement, les commandes de la machine attendent (par défaut) ;
* `autonome` : les commandes ordinaires du projet passent aussi.

Aucun des trois ne lève ce qui se demande toujours : commande sensible, sortie du projet, configuration de git.
"""
from __future__ import annotations

import json
import threading
from typing import Any

from backend.core import etat

MODES = ("demander", "modifier", "autonome")
DEFAUT = "modifier"
_GARDES = 500
_verrou = threading.Lock()


def _fichier():
    return etat.chemin("config", "modes_accord.json")


def _lire() -> dict[str, str]:
    try:
        lus = json.loads(_fichier().read_text(encoding="utf-8"))
        return {str(k): v for k, v in lus.items() if v in MODES}
    except (OSError, ValueError, AttributeError):
        return {}


def mode_de(conversation_id: str) -> str:
    return _lire().get(conversation_id, DEFAUT) if conversation_id else DEFAUT


def choisir(conversation_id: str, mode: str) -> str:
    if mode not in MODES:
        raise ValueError(f"mode inconnu : {mode}")
    with _verrou:
        modes = _lire()
        modes.pop(conversation_id, None)
        if mode != DEFAUT:
            modes[conversation_id] = mode
        f = _fichier()
        provisoire = f.with_suffix(".tmp")
        provisoire.write_text(json.dumps(dict(list(modes.items())[-_GARDES:])), encoding="utf-8")
        provisoire.replace(f)
    return mode


def de_la_session(session: Any) -> str:
    """Le mode de la conversation que sert cette session d'agent ; le défaut pour une mission."""
    morceaux = str(getattr(session, "cle", "") or "").split(":")
    return mode_de(morceaux[1]) if morceaux[0] == "conversation" and len(morceaux) > 1 else DEFAUT


def autonome(session: Any) -> bool:
    return de_la_session(session) == "autonome"
