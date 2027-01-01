"""Comment le chat répond, choisi par conversation (2026-12-27).

Le style part à la fin de chaque message, pas dans la consigne du départ : changé en cours de route, il vaudrait sinon pour la
session suivante seulement, et un petit modèle l'oublie au bout de trois tours. Il porte sur la forme, jamais sur ce qui est vérifié."""
from __future__ import annotations

from typing import Any

STYLES: dict[str, str] = {
    "court": "réponds en trois phrases au plus, la réponse d'abord, sans introduction ni résumé. Une liste seulement si on te demande "
             "une liste. Si un avertissement compte, garde-le.",
    "explique": "explique le pourquoi en plus de la réponse : le principe, un exemple concret, et ce qui changerait la conclusion. "
                "Définis chaque terme technique la première fois, en quelques mots.",
    "apprentissage": "l'opérateur veut apprendre à le faire. Avance par petites étapes, dis l'idée derrière chacune, et laisse-lui à chaque "
                     "fois un morceau court et utile à faire lui-même, puis attends son essai avant de continuer. Corrige son essai "
                     "en partant de ce qui est juste. S'il demande la solution, donne-la.",
}


def pour_ce_message(style: Any) -> str:
    """`""` pour le style normal ou un nom inconnu : un mauvais réglage ne doit pas empêcher de répondre."""
    consigne = STYLES.get(style) if isinstance(style, str) else None
    return f"\n\n[Style choisi par l'opérateur, à suivre sans en parler : {consigne}]" if consigne else ""
