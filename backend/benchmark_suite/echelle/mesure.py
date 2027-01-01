"""Les règles de mesure, sans carte ni base : monter ou descendre, noter, comparer deux modèles.

Tout se recalcule depuis l'historique des réponses : une mesure coupée reprend à l'épreuve près, sans état à garder.
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping, Optional

from backend.benchmark_suite.echelle.epreuve import NIVEAUX

DEPART = 3
#: Pente de la courbe de réussite. À 1,5, un modèle réussit 82 % des épreuves un niveau sous le sien et 18 % un niveau au-dessus.
PENTE = 1.5
#: Une comparaison s'arrête quand l'écart est vingt fois plus vraisemblable qu'une égalité (équivalent d'un risque de 5 %, valable
#: même en regardant après chaque lot : SERPANT, https://proceedings.mlr.press/v306/gu26l.html).
SEUIL_DUEL = 20.0
#: Niveaux joués au-dessus du blocage, ou de la réussite la plus haute, et épreuves à chacun.
SONDES, ESSAIS_PAR_SONDE = 2, 2

Historique = Mapping[int, list[bool]]


def _etat(essais: list[bool]) -> str:
    n, s = len(essais), sum(essais)
    if n < 2 or n % 2:
        return "a_jouer"
    if 2 * s == n:
        return "a_jouer" if n < 4 else "limite"
    return "acquis" if 2 * s > n else "hors"


def prochain(h: Historique, fin: int = 6, maximum: int = 24, haut: int = NIVEAUX[-1]) -> Optional[int]:
    """Le niveau de la prochaine épreuve, ou `None` quand le niveau du modèle est encadré, vu `fin` fois des deux côtés, et que les
    niveaux du dessus ont été essayés aussi.
    `haut` : le dernier niveau que la fenêtre du modèle lui permet de jouer."""
    if haut < 1 or sum(len(v) for v in h.values()) >= maximum:
        return None
    niveaux = [n for n in NIVEAUX if n <= haut]
    n, vus = min(DEPART, haut), set()
    while n not in vus:
        vus.add(n)
        e = _etat(h.get(n, []))
        if e == "a_jouer":
            return n
        if e == "limite":
            break
        suivant = n + (1 if e == "acquis" else -1)
        if suivant not in niveaux:
            break
        n = suivant
    e = _etat(h.get(n, []))
    # Les deux niveaux qui entourent la bascule ; au bout de l'échelle, le dernier seul.
    voisins = {n, n - 1 if e != "acquis" else n + 1} & set(niveaux)
    if e == "limite":
        voisins = {n}
    manque = [k for k in sorted(voisins) if len(h.get(k, [])) < fin]
    if manque:
        return min(manque, key=lambda k: len(h.get(k, [])))
    # Un modèle peut rater le simple et réussir le difficile : bloqué, il joue encore les niveaux du dessus (2026-12-28, demande
    # de l'opérateur). Heretic, deux échecs en code au niveau 3, n'avait jamais vu les niveaux 4 à 7. Une réussite repousse la limite.
    bloque = max(voisins)
    plafond = max([bloque] + [k for k, v in h.items() if any(v)])
    return next((k for k in range(bloque + 1, min(haut, plafond + SONDES) + 1) if len(h.get(k, [])) < ESSAIS_PAR_SONDE), None)


def _p(theta: float, niveau: float) -> float:
    return 1 / (1 + math.exp(-PENTE * (theta - niveau)))


def noter(essais: Iterable[tuple[float, bool]]) -> Optional[tuple[float, float]]:
    """(note, erreur) sur l'échelle des niveaux : à la note N, une épreuve de niveau N est réussie une fois sur deux.

    Maximum de vraisemblance avec un a priori large autour de 3 : sans lui, un modèle qui réussit tout vaudrait l'infini."""
    liste = list(essais)
    if not liste:
        return None
    t = 3.0
    for _ in range(60):
        g = (3.0 - t) / 4
        i = 1 / 4
        for b, ok in liste:
            p = _p(t, b)
            g += PENTE * ((1 if ok else 0) - p)
            i += PENTE ** 2 * p * (1 - p)
        pas = max(-1.0, min(1.0, g / i))
        t += pas
        if abs(pas) < 1e-6:
            break
    i = 1 / 4 + sum(PENTE ** 2 * _p(t, b) * (1 - _p(t, b)) for b, _ in liste)
    return round(t, 2), round(1 / math.sqrt(i), 2)


def e_valeur(a: int, b: int) -> float:
    """Force de la preuve qu'un des deux modèles gagne plus souvent, sur `a` + `b` épreuves où un seul des deux a réussi."""
    n = a + b
    return math.exp(n * math.log(2) + math.lgamma(a + 1) + math.lgamma(b + 1) - math.lgamma(n + 2))


def verdict_duel(paires: Iterable[tuple[bool, bool]]) -> dict:
    liste = list(paires)
    a = sum(1 for x, y in liste if x and not y)
    b = sum(1 for x, y in liste if y and not x)
    e = e_valeur(a, b)
    return {"epreuves": len(liste), "reussies": [sum(x for x, _ in liste), sum(y for _, y in liste)], "seul": [a, b],
            "preuve": round(min(e, 1e6), 2), "gagnant": (0 if a > b else 1) if e >= SEUIL_DUEL else None}
