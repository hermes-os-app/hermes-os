"""`config/jarvis.yaml`, lu une fois et validé : une recette invalide doit se voir au démarrage."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from backend.core.proprietaire import nommer

FICHIER = Path(__file__).resolve().parents[2] / "config" / "jarvis.yaml"


class ReglagesInvalides(ValueError):
    pass


def _a_soi() -> dict[str, Any]:
    """Ce qui n'appartient qu'à cette machine (notes lues, mots à reconnaître) : hors du dépôt, prioritaire, jamais livré."""
    from backend.core import etat

    fichier = etat.chemin("config", "jarvis.yaml")
    lu = yaml.safe_load(fichier.read_text(encoding="utf-8")) if fichier.is_file() else None
    if lu is not None and not isinstance(lu, dict):
        raise ReglagesInvalides(f"{fichier} : un dictionnaire est attendu")
    return lu or {}


def _poser(base: dict[str, Any], dessus: dict[str, Any]) -> dict[str, Any]:
    return {**base, **{k: _poser(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
                       for k, v in dessus.items()}}


@lru_cache(maxsize=1)
def reglages() -> dict[str, Any]:
    from backend.factory.roles import registre

    brut = nommer(_poser(yaml.safe_load(FICHIER.read_text(encoding="utf-8")) or {}, _a_soi()))
    roles = registre().roles
    for nom, recette in (brut.get("recettes") or {}).items():
        cles: set[str] = set()
        for etage in recette.get("etages") or []:
            for etape in etage:
                if etape["cle"] in cles:
                    raise ReglagesInvalides(f"{nom} : clé {etape['cle']} en double")
                cles.add(etape["cle"])
                role = roles.get(etape["role"])
                if role is None or role.ecrit:
                    raise ReglagesInvalides(f"{nom}/{etape['cle']} : rôle inconnu ou qui écrit ({etape['role']})")
    if not brut.get("agents", {}).get("combinaisons"):
        raise ReglagesInvalides("agents.combinaisons vide : aucune tâche ne saurait sur quel modèle partir")
    return brut


def recettes() -> dict[str, Any]:
    return reglages()["recettes"]


def combinaisons() -> dict[str, dict[str, str]]:
    return reglages()["agents"]["combinaisons"]
