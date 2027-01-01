"""Toujours, demander ou jamais : ce que l'opérateur a choisi pour chaque action du chat, et les dossiers interdits.

Un choix s'écrit dans la Garde et nulle part ailleurs. Il ne peut pas tout : une action de `GRAVES` publie, installe, ou durerait au-delà
de la conversation ; elle se refuse pour toujours, mais ne s'accorde pas d'avance. Un fichier illisible rend les réglages d'origine pour
« toujours », et reste sans effet pour « jamais » : l'écran montre alors la liste vide, au lieu de laisser croire à un interdit.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte

TOUJOURS, DEMANDER, JAMAIS = "toujours", "demander", "jamais"
CHOIX = (TOUJOURS, DEMANDER, JAMAIS)
GRAVES = frozenset({"factory.fusionner", "amelioration.installer", "amelioration.annuler", "routines.approuver", "chat.retenir",
                    "fichiers.lire", "fichiers.ecrire"})
_verrou = threading.Lock()


def _fichier() -> Path:
    return etat.chemin("config", "choix_outils.json")


def lire() -> dict[str, Any]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        actions, dossiers = d.get("actions") or {}, d.get("dossiers") or []
    except (OSError, ValueError, AttributeError):
        actions, dossiers = {}, []
    return {"actions": {str(k): v for k, v in actions.items() if v in CHOIX}, "dossiers": [str(x) for x in dossiers]}


def pour(action: str, demande_d_origine: bool) -> str:
    """Ce qui vaut pour cette action : le choix de l'opérateur, sinon son réglage d'origine."""
    choix = lire()["actions"].get(action, "")
    if choix == TOUJOURS and action in GRAVES:
        choix = ""
    return choix or (DEMANDER if demande_d_origine else TOUJOURS)


def choisir(action: str, choix: str) -> None:
    from backend.mcp_server.cockpit import _PAR_NOM, ACCORD, LECTURE

    a = _PAR_NOM.get(action)
    if a is None or a.risque == LECTURE and action not in GRAVES:
        raise ValueError("action inconnue, ou qui ne fait que lire")
    if choix not in CHOIX:
        raise ValueError("choix : toujours, demander ou jamais")
    if choix == TOUJOURS and action in GRAVES:
        raise ValueError("cette action se demande à chaque fois")
    origine = DEMANDER if a.risque == ACCORD else TOUJOURS
    with _verrou:
        d = lire()
        d["actions"].pop(action, None)
        if choix != origine:
            d["actions"][action] = choix
        ecrire_texte(_fichier(), json.dumps(d, ensure_ascii=False, indent=1))


def interdire(chemin: str) -> None:
    cible = Path(chemin).expanduser()
    if not cible.is_absolute() or not cible.is_dir():
        raise ValueError("ce dossier n'existe pas : donne son chemin complet")
    cible = cible.resolve()
    if cible == Path(cible.anchor) or cible == Path.home().resolve():
        raise ValueError("ce dossier contient tout le reste : choisis plus précis")
    with _verrou:
        d = lire()
        d["dossiers"] = sorted({*d["dossiers"], str(cible)})
        ecrire_texte(_fichier(), json.dumps(d, ensure_ascii=False, indent=1))


def permettre(chemin: str) -> bool:
    with _verrou:
        d = lire()
        if chemin not in d["dossiers"]:
            return False
        d["dossiers"].remove(chemin)
        ecrire_texte(_fichier(), json.dumps(d, ensure_ascii=False, indent=1))
    return True


def dossier_interdit(chemin: str | Path) -> str:
    """Le dossier interdit qui contient ce chemin, ou « »."""
    dossiers = lire()["dossiers"]
    if not dossiers or not str(chemin):
        return ""
    try:
        cible = Path(chemin).expanduser().resolve()
    except (OSError, ValueError, RuntimeError):
        return dossiers[0]
    return next((d for d in dossiers if cible.is_relative_to(d)), "")


def commande_interdite(commande: str, cwd: str) -> str:
    """Le dossier interdit que nomme cette commande. Une lecture de texte, pas une cloison : `cd` et les variables y échappent, et la
    commande garde sa carte. Le terminal isolé, lui, ne voit que le projet."""
    if not lire()["dossiers"]:
        return ""
    if dossier := dossier_interdit(cwd or "/"):
        return dossier
    for mot in re.split(r"[\s'\"=;|&<>()]+", commande or ""):
        if "/" in mot or mot.startswith(("~", ".")):
            if dossier := dossier_interdit(mot if mot.startswith(("/", "~")) else Path(cwd or "/") / mot):
                return dossier
    return ""


def vue() -> dict[str, Any]:
    from backend.mcp_server.cockpit import ACCORD, CATALOGUE, LECTURE

    return {"actions": [{"action": a.nom, "nom": a.aide.split(". ")[0], "choix": pour(a.nom, a.risque == ACCORD), "grave": a.nom in GRAVES}
                        for a in CATALOGUE if a.risque != LECTURE], "dossiers": lire()["dossiers"]}
