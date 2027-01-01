"""Créer un projet neuf sous la racine des projets de l'opérateur.

Une seule implémentation pour deux entrées : « Convertir en mission » de
l'Assistant (`conversation/routes.py`) et le téléphone
(`mobile/routes.py`). Un projet validé ouvre l'écriture à l'agent dans
son dossier : la création ne prend donc **qu'un nom**, jamais un chemin,
et n'adopte jamais en douce un dossier déjà rempli — celui-là se choisit
comme projet existant, en connaissance de cause.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

NOM_DE_DOSSIER = re.compile(r"^[\w][\w .\-]{0,79}$")


def racine_des_projets() -> Path:
    """Là où vivent les projets de l'opérateur (`~/Projects/Pong Android`…)."""
    return Path.home() / "Projects"


@dataclass
class Espace:
    projet: Optional[Any] = None
    erreur: str = ""


def creer_espace(nom: str, racine: Path, description: str) -> Espace:
    from backend.projects.store import get_project_store

    nom = (nom or "").strip()
    if not NOM_DE_DOSSIER.match(nom) or ".." in nom:
        return Espace(erreur="Nom de dossier invalide : lettres, chiffres, espaces, « - », « _ » ou « . ».")
    dossier = racine / nom
    if dossier.exists() and (not dossier.is_dir() or any(dossier.iterdir())):
        return Espace(erreur=f"{dossier} existe déjà et n'est pas vide : choisis-le parmi les "
                             "projets existants, ou un autre nom.")
    dossier.mkdir(parents=True, exist_ok=True)
    magasin = get_project_store()
    projet = magasin.trouver_par_racine(str(dossier)) or magasin.create(
        name=nom, description=description, root_path=str(dossier))
    projet = magasin.validate(projet.id) or projet
    if getattr(projet, "validation_status", None) != "valid":
        return Espace(erreur=f"Dossier créé mais non validé : {getattr(projet, 'validation_detail', '')}")
    return Espace(projet=projet)
