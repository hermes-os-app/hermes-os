"""Le prénom de la personne chez qui Hermes OS tourne, et les phrases qui la nomment.

Les consignes sont écrites pour « l'utilisateur » : elles se lisent telles quelles tant que personne n'a dit son prénom, et le
dépôt ne nomme personne (2026-12-31 ; avant, les consignes de Jarvis portaient le prénom et les proches de leur auteur, et
l'installateur Windows emportait ceux des proches).
"""
from __future__ import annotations

import re
from typing import Any

#: Un prénom entre dans des consignes : ni ponctuation, ni retour à la ligne qui en changerait le sens.
PRENOM = re.compile(r"[^\W\d_]+(?:[ '’-][^\W\d_]+){0,3}")
_CIBLE = re.compile(r"\b(?P<de>[Dd])e l'utilisateur\b|(?P<que>[Qq]u|\b[Ll]orsqu|\b[Pp]uisqu)e l'utilisateur\b|\b[Ll]'utilisateur\b")


def valide(prenom: str) -> str:
    propre = " ".join(prenom.split())
    if propre and (len(propre) > 40 or not PRENOM.fullmatch(propre)):
        raise ValueError("un prénom seulement : des lettres, un espace ou un trait d'union, 40 caractères au plus")
    return propre


def prenom() -> str:
    from backend.jarvis.carnet import carnet

    try:
        return valide(str(carnet().options().get("prenom") or ""))
    except ValueError:
        return ""


def nommer(quoi: Any, nom: str | None = None) -> Any:
    """`quoi` (texte, liste ou dictionnaire) où « l'utilisateur » devient le prénom, avec l'élision : « d'Anna », « de Paul »."""
    nom = prenom() if nom is None else nom
    if not nom:
        return quoi
    if isinstance(quoi, dict):
        return {k: nommer(v, nom) for k, v in quoi.items()}
    if isinstance(quoi, (list, tuple)):
        return type(quoi)(nommer(v, nom) for v in quoi)
    if not isinstance(quoi, str):
        return quoi
    elide = nom[0].lower() in "aeiouyàâäéèêëîïôöùûü"

    def ecrire(m: re.Match[str]) -> str:
        for debut in (m["de"], m["que"]):
            if debut:
                return f"{debut}'{nom}" if elide else f"{debut}e {nom}"
        return nom

    return _CIBLE.sub(ecrire, quoi)
