"""« Un seul modèle » (2026-12-26) : le même pour le chat, les missions et l'Atelier.

Chaque changement de modèle recharge ses poids (20 à 60 s ici) ; une carte de 12 Go n'en tient de toute façon qu'un.
Éteint par défaut. Allumé, il passe devant les choix par rôle sans les effacer : ils reviennent dès qu'on l'éteint.
Hors de portée : la vision, l'OCR, l'embedding et Jarvis, qui ont leurs propres modèles.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger(__name__)


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("config", "modele_unique.json")


def choisi() -> str:
    """Le tag enregistré, `""` si le réglage est éteint."""
    try:
        return str(json.loads(_fichier().read_text(encoding="utf-8")).get("modele") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def actif() -> str:
    """Le tag à servir, `""` s'il n'est plus servable : un modèle retiré ne doit pas bloquer tout le reste."""
    tag = choisi()
    if not tag:
        return ""
    from backend.factory.modeles import candidats

    if tag in candidats():
        return tag
    logger.warning("modèle unique %r ignoré : il n'est plus servable", tag)
    return ""


def regler(tag: str) -> None:
    """`""` éteint. `ValueError` si le modèle ne peut pas tenir l'agent."""
    from backend.factory.modeles import candidats

    if not tag:
        _fichier().unlink(missing_ok=True)
        return
    if tag not in candidats():
        raise ValueError(f"{tag!r} ne peut pas servir le chat et l'Atelier : absent, ou fenêtre trop courte pour l'agent")
    ecrire_texte(_fichier(), json.dumps({"modele": tag}))


def vue() -> dict[str, object]:
    from backend.factory.modeles import candidats

    return {"modele": choisi(), "servable": bool(actif()), "candidats": candidats()}
