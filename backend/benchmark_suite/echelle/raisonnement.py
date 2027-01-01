"""Compétence « raisonnement » : des énigmes à solution unique, vérifiée par énumération.

*Rangement* : qui est à quelle place, avec quel métier, d'après des indices ; le niveau ajoute des places, un attribut et des
indices indirects. *Registre* : suivre l'état d'un système après une suite d'opérations ; le niveau ajoute des opérations qui
dépendent de l'état. Au niveau 5, un rangement donne le départ d'un registre. Tout se juge sur une seule valeur exacte.
"""
from __future__ import annotations

import itertools
import random
from typing import Any, Callable

import numpy as np

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, derniere_ligne, hasard

NOMS = ["Ada", "Basile", "Chloé", "Damien", "Elsa", "Farid", "Gina"]
METIERS = ["boulanger", "pilote", "médecin", "juge", "peintre", "facteur", "libraire"]
ANIMAUX = ["un chat", "un chien", "un lapin", "une tortue", "un perroquet", "un furet", "un hamster"]


def _rangement(niveau: int, r: random.Random) -> tuple[str, str, int]:
    n = {1: 3, 2: 4, 3: 5, 4: 5, 5: 6, 6: 6, 7: 6}[niveau]
    attributs = [r.sample(NOMS, n)] + ([r.sample(METIERS, n)] if niveau >= 2 else []) + ([r.sample(ANIMAUX, n)] if niveau >= 4 else [])
    # Une solution : pour chaque attribut, la place de chacune de ses valeurs.
    places = [dict(zip(v, r.sample(range(1, n + 1), n))) for v in attributs]

    def dire(a: int, v: str) -> str:
        return v if a == 0 else f"le {v}" if a == 1 else f"la personne qui a {v}"

    def indices() -> list[tuple[str, tuple[int, ...], Callable[..., bool]]]:
        """(texte, attributs concernés, prédicat sur leurs places)."""
        sortie = []
        tous = [(a, v) for a, vs in enumerate(attributs) for v in vs]
        for (a, v), (b, w) in itertools.permutations(tous, 2):
            pa, pb = places[a][v], places[b][w]
            x, y = dire(a, v), dire(b, w)
            maj = x[0].upper() + x[1:]
            if a != b and pa == pb and niveau <= 3:
                sortie.append((f"{maj} et {y} sont la même personne.", a, v, b, w, lambda p, q: p == q))
            if a != b and pa != pb:
                sortie.append((f"{maj} et {y} sont deux personnes différentes.", a, v, b, w, lambda p, q: p != q))
            if pa < pb:
                sortie.append((f"{maj} est quelque part à gauche de {y}.", a, v, b, w, lambda p, q: p < q))
            if abs(pa - pb) == 1 and (a, v) < (b, w):
                sortie.append((f"{maj} et {y} sont voisins.", a, v, b, w, lambda p, q: abs(p - q) == 1))
            if abs(pa - pb) == 2 and (a, v) < (b, w):
                sortie.append((f"Il y a exactement une personne entre {x} et {y}.", a, v, b, w, lambda p, q: abs(p - q) == 2))
        for a, v in tous:
            p0 = places[a][v]
            x = dire(a, v)
            maj = x[0].upper() + x[1:]
            if p0 not in (1, n):
                sortie.append((f"{maj} n'est pas à une extrémité.", a, v, a, v, lambda p, q: p not in (1, n)))
            if niveau <= 2:
                sortie.append((f"{maj} est à la place {p0}.", a, v, a, v, lambda p, q, p0=p0: p == p0))
        return sortie

    dispo = indices()
    r.shuffle(dispo)
    # Toutes les places possibles d'un attribut (720 à six places), et ce que chaque indice en laisse. Compter les solutions revient à
    # multiplier des matrices : trois boucles imbriquées mettaient dix secondes par énigme de niveau 5.
    perms = np.array(list(itertools.permutations(range(1, n + 1))))
    rang = [{v: i for i, v in enumerate(vs)} for vs in attributs]
    paires = [(x, y) for x in range(len(attributs)) for y in range(x + 1, len(attributs))]
    vues: dict[int, tuple[tuple[int, int], Any]] = {}

    def masque(ind: tuple) -> tuple[tuple[int, int], Any]:
        """(attributs, matrice des places permises), une seule fois par indice."""
        if id(ind) not in vues:
            _, a, v, b, w, f = ind
            table = np.array([[bool(f(p, q)) for q in range(n + 1)] for p in range(n + 1)])
            pa, pb = perms[:, rang[a][v]], perms[:, rang[b][w]]
            if a == b:
                vues[id(ind)] = (a, a), table[pa, pb]
            else:
                m = table[np.ix_(pa, pb)]
                vues[id(ind)] = ((a, b), m) if a < b else ((b, a), m.T)
        return vues[id(ind)]

    choisis: list[tuple] = []

    def solutions(ind: list[tuple]) -> int:
        seuls = [np.ones(len(perms), bool) for _ in attributs]
        croises = {k: np.ones((len(perms), len(perms)), bool) for k in paires}
        for (x, y), m in map(masque, ind):
            if x == y:
                seuls[x] &= m
            else:
                croises[x, y] &= m
        if len(attributs) == 1:
            return int(seuls[0].sum())
        m01 = croises[0, 1] & seuls[0][:, None] & seuls[1][None, :]
        if len(attributs) == 2:
            return int(m01.sum())
        m02, m12 = croises[0, 2] & seuls[2][None, :], croises[1, 2]
        return int((m01 * (m02.astype(np.float32) @ m12.astype(np.float32).T)).sum(dtype=np.float64))

    # On ajoute des indices jusqu'à l'unicité, puis on retire ceux qui ne servent pas : chaque indice restant est nécessaire.
    pas = 4 if n >= 5 else 1
    while solutions(choisis) != 1:
        if not dispo:
            raise ValueError("énigme sans solution unique")
        choisis += [dispo.pop() for _ in range(min(pas, len(dispo)))]
    for i in list(choisis):
        reste = [x for x in choisis if x is not i]
        if solutions(reste) == 1:
            choisis = reste
    r.shuffle(choisis)
    a = r.randrange(len(attributs))
    place = r.randint(1, n)
    qui = next(v for v, p in places[0].items() if p == place)
    texte = (f"{n} personnes sont alignées, place 1 à gauche, place {n} à droite : {', '.join(sorted(attributs[0]))}."
             + (f" Chacune a un métier différent : {', '.join(sorted(attributs[1]))}." if len(attributs) > 1 else "")
             + (f" Chacune a un animal différent : {', '.join(sorted(attributs[2]))}." if len(attributs) > 2 else "")
             + "\n\nIndices :\n" + "\n".join("- " + t[0].replace(" de le ", " du ") for t in choisis))
    if len(attributs) == 1:
        return texte + f"\n\nQui est à la place {place} ?", qui, place
    a = r.randint(1, len(attributs) - 1)
    v = r.choice(attributs[a])
    qui = next(x for x, p in places[0].items() if p == places[a][v])
    return texte + f"\n\nComment s'appelle {dire(a, v)} ?", qui, places[a][v]


def _appliquer(op: tuple, e: dict[str, int]) -> None:
    g, a, b, c, q = op
    if g == "ajoute":
        e[a] += q
    elif g == "deplace":
        d = min(q, e[a])
        e[a], e[b] = e[a] - d, e[b] + d
    elif g == "double":
        e[a] *= 2
    elif g == "echange":
        e[a], e[b] = e[b], e[a]
    elif g == "si":
        e[c if e[a] > e[b] else a] += q
    elif g == "moitie":
        d = e[a] // 2
        e[a], e[b] = e[a] - d, e[b] + d
    elif g == "max":
        m = min(e, key=lambda x: (-e[x], x))
        e[m] = max(0, e[m] - q)
    elif g == "tourne":
        e[a], e[b], e[c] = e[c], e[a], e[b]
    elif g == "copie":
        e[a] = e[b]
    elif e[a] % 2 == 1:
        e[b], e[c] = e[c], e[b]


def _dire(op: tuple) -> str:
    g, a, b, c, q = op
    return {
        "ajoute": f"Ajoute {q} billes dans {a}.",
        "deplace": f"Déplace {q} billes de {a} vers {b} (toutes celles de {a} s'il y en a moins).",
        "double": f"Double le contenu de {a}.",
        "echange": f"Échange les contenus de {a} et {b}.",
        "si": f"Si {a} contient strictement plus de billes que {b}, ajoute {q} billes dans {c} ; sinon, ajoute {q} billes dans {a}.",
        "moitie": f"Déplace la moitié de {a}, arrondie à l'entier inférieur, vers {b}.",
        "max": f"Retire {q} billes de la boîte la plus remplie (la première dans l'ordre alphabétique en cas d'égalité ; pas en dessous de zéro).",
        "tourne": f"En même temps : {a} reçoit le contenu de {c}, {b} celui de {a}, {c} celui de {b}.",
        "copie": f"Remplace le contenu de {a} par autant de billes qu'en contient {b} ({b} ne change pas).",
        "si2": f"Si le nombre de billes de {a} est impair, échange les contenus de {b} et {c} ; sinon ne fais rien."}[g]


def _registre(niveau: int, r: random.Random, longueur: int, inconnues: dict[str, int] | None = None) -> tuple[str, str]:
    """`inconnues` : des contenus de départ que l'énoncé ne donne pas. Le résultat doit dépendre de chacun, sinon il ne sert à rien."""
    inconnues = inconnues or {}
    boites = "ABCDEFG"[:{1: 3, 2: 4, 3: 5, 4: 6}.get(niveau, 7)]
    genres = ["ajoute", "deplace"] + (["double", "echange"] if niveau >= 2 else []) + (["si", "moitie"] if niveau >= 3 else []) \
        + (["max", "tourne"] if niveau >= 4 else []) + (["copie", "si2"] if niveau >= 5 else [])
    while True:
        debut = {b: r.randint(1, 20) for b in boites}
        debut.update(inconnues)
        e, ops = dict(debut), []
        while len(ops) < longueur:
            a, b, c = r.sample(boites, 3)
            op = (r.choice(genres), a, b, c, r.randint(2, 9))
            if op[0] == "double" and e[a] > 60:
                continue
            _appliquer(op, e)
            ops.append(op)
        if not inconnues:
            q = r.choice(boites)
            break
        autres = []
        for cache, vrai in inconnues.items():
            for x in set(range(1, 7)) - {vrai}:
                autres.append({**debut, cache: x})
                for op in ops:
                    _appliquer(op, autres[-1])
        sensibles = [b for b in boites if all(o[b] != e[b] for o in autres)]
        if sensibles:
            q = r.choice(sensibles)
            break
    donnees = ", ".join(f"{b} = " + (f"la place trouvée à l'énigme {list(inconnues).index(b) + 1}" if b in inconnues else str(v)) for b, v in debut.items())
    texte = (f"Des boîtes contiennent des billes : {donnees}.\n\nEffectue ces opérations dans l'ordre :\n"
             + "\n".join(f"{i + 1}. {_dire(o)}" for i, o in enumerate(ops)) + f"\n\nCombien de billes contient {q} à la fin ?")
    return texte, str(e[q])


def _chaine(r: random.Random, enigmes: int, longueur: int) -> tuple[str, str]:
    """Le niveau 5 d'avant se résolvait en 3 000 à 7 000 jetons, sans une faute (Bonsai, 2026-12-25) : ici, une erreur au début perd la fin."""
    textes, places = [], {}
    for i in range(enigmes):
        enigme, _, places["ABC"[i]] = _rangement(5, r)
        textes.append(f"Énigme {i + 1}. " + enigme.replace("Comment s'appelle", "Trouve à quelle place se tient").removesuffix(" ?") + ".")
    suite, attendu = _registre(5, r, longueur, places)
    return "\n\n".join(textes) + "\n\nLes places, de 1 à 6, servent ensuite.\n\n" + suite, attendu


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("raisonnement", niveau, graine)
    if graine % 2:
        enonce, attendu = _registre(niveau, r, {1: 5, 2: 8, 3: 12, 4: 24, 5: 45, 6: 80, 7: 130}[niveau])
    else:
        enonce, attendu = _chaine(r, {5: 1, 6: 2, 7: 3}[niveau], {5: 20, 6: 30, 7: 45}[niveau]) if niveau >= 5 else _rangement(niveau, r)[:2]

    def juger(texte: str, _monde: Any) -> Verdict:
        donne = derniere_ligne(texte, "réponse")
        ok = donne.split()[:1] == [attendu] if attendu.isdigit() else donne.lower().startswith(attendu.lower())
        return Verdict(ok, "" if ok else f"attendu {attendu}, obtenu {donne[:60] or 'rien'}")
    return Epreuve("raisonnement", niveau, graine,
                   [{"role": "user", "content": enonce + "\n\nTermine par une ligne « Réponse : » suivie de la seule valeur demandée."}],
                   juger, max_jetons=6000 if niveau < 4 else 8000, fenetre=16384, detail={"famille": "registre" if graine % 2 else "rangement"})
