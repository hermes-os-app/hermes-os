"""Frontière de Pareto des candidats d'une décision de routage.

Une moyenne pondérée choisit toujours *un* gagnant, même quand aucun ne
domine : le modèle le plus fiable et le plus rapide peuvent être deux
modèles différents, et le chiffre unique efface ce compromis. Ce module le
rend visible : quels candidats ne sont battus par personne sur toutes les
dimensions à la fois, et qui est le meilleur dimension par dimension.

## La règle de domination, et pourquoi elle est stricte

A domine B si, sur **chaque** dimension, A est au moins aussi bon que B, et
strictement meilleur sur une. Une dimension **non mesurée** pour l'un des
deux interdit la comparaison sur celle-ci, et donc toute domination : on ne
déclare pas qu'un modèle en bat un autre sur un axe que personne n'a mesuré.
Conséquence voulue : avec peu de mesures, presque tout le monde est sur la
frontière — c'est la vérité, pas un défaut.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

#: Les dimensions, toutes orientées « plus grand = mieux » et dans 0..1.
DIMENSIONS: tuple[str, ...] = ("quality", "speed", "reliability",
                               "resource_efficiency", "energy_efficiency")

#: Libellés des « meilleur … » exposés au Cockpit.
MEILLEURS = {
    "quality": "best_quality",
    "speed": "best_speed",
    "reliability": "best_reliability",
    "resource_efficiency": "best_resource_efficiency",
    "energy_efficiency": "best_energy_efficiency",
}


def domine(a: dict[str, Optional[float]], b: dict[str, Optional[float]]) -> bool:
    strictement = False
    compare = 0
    for dim in DIMENSIONS:
        va, vb = a.get(dim), b.get(dim)
        if va is None and vb is None:
            continue
        if va is None or vb is None:
            return False
        compare += 1
        if va < vb:
            return False
        if va > vb:
            strictement = True
    return compare > 0 and strictement


def frontiere(candidats: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """`candidats` : dicts portant `model_id`, `dims` (dimension → valeur ou
    `None`) et `score` (le score pondéré de la politique active).

    Rend la frontière, qui domine qui, le meilleur par dimension (`None`
    quand personne n'est mesuré sur celle-ci), le meilleur global (le score
    de la politique) et `dominant` — le candidat qui domine tous les autres,
    ou `None`, ce qui est le cas général.
    """
    liste = [c for c in candidats if c.get("model_id")]
    domine_par: dict[str, list[str]] = {c["model_id"]: [] for c in liste}
    for a in liste:
        for b in liste:
            if a is not b and domine(a.get("dims") or {}, b.get("dims") or {}):
                domine_par[b["model_id"]].append(a["model_id"])
    front = [c["model_id"] for c in liste if not domine_par[c["model_id"]]]

    meilleurs: dict[str, Optional[str]] = {}
    for dim in DIMENSIONS:
        mesures = [(c["dims"][dim], c["model_id"]) for c in liste
                   if (c.get("dims") or {}).get(dim) is not None]
        if not mesures:
            meilleurs[MEILLEURS[dim]] = None
            continue
        haut = max(v for v, _ in mesures)
        gagnants = [m for v, m in mesures if v == haut]
        # Ex aequo : personne n'est « le » meilleur.
        meilleurs[MEILLEURS[dim]] = gagnants[0] if len(gagnants) == 1 else None
    meilleurs["best_overall"] = (max(liste, key=lambda c: c.get("score", 0.0))["model_id"]
                                 if liste else None)

    dominant = None
    if len(liste) > 1:
        for c in liste:
            autres = [o for o in liste if o is not c]
            if all(domine(c.get("dims") or {}, o.get("dims") or {}) for o in autres):
                dominant = c["model_id"]
                break
    return {"frontier": front, "dominated_by": {k: v for k, v in domine_par.items() if v},
            "best": meilleurs, "dominant": dominant}


def etiquettes(model_id: str, resultat: dict[str, Any]) -> list[str]:
    """Les étiquettes d'un candidat : `pareto`, `best_speed`, …"""
    tags = ["pareto"] if model_id in resultat.get("frontier", []) else []
    tags += [nom for nom, gagnant in (resultat.get("best") or {}).items() if gagnant == model_id]
    return tags


__all__ = ["DIMENSIONS", "domine", "etiquettes", "frontiere"]
