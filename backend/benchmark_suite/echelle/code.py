"""Compétence « code » : écrire un programme jugé par des tests qu'il ne voit pas.

Deux familles alternent. *Traitement* : une fonction qui applique une suite de règles, dont le nombre et les interactions
montent avec le niveau. *Langage* : l'interpréteur d'un petit langage dont la syntaxe et les priorités sont tirées au sort,
pour qu'aucun interpréteur appris ne convienne tel quel. Les attendus viennent d'une solution de référence exécutée ici.
"""
from __future__ import annotations

import copy
import json
import random
import tempfile
from pathlib import Path
from typing import Any, Callable

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, code_python, hasard

VILLES, CLIENTS = ["Lyon", "Brest", "Nice", "Lille", "Metz"], ["Ada", "Bruno", "Chloé", "Denis", "Emma", "Farid", "Gaëlle"]
STATUTS = ["payée", "annulée", "en attente"]
Regle = tuple[str, Callable[[list[dict]], list[dict]]]


def _commandes(r: random.Random, n: int) -> list[dict]:
    return [{"id": r.randint(1, max(4, n)), "client": r.choice(CLIENTS), "ville": r.choice(VILLES), "statut": r.choice(STATUTS),
             "montant": r.randint(1, 40) * 25, "jour": r.randint(1, 30)} for _ in range(n)]


def _regles(r: random.Random) -> list[Regle]:
    """Une règle de chaque sorte, paramètres tirés. L'ordre d'application est celui du texte : il compte."""
    s, v, seuil, k = r.choice(STATUTS), r.choice(VILLES), r.randint(4, 12) * 25, r.randint(1, 3)
    pct, plafond, ecart = r.choice([5, 10, 15, 30]), r.randint(12, 40) * 25, r.randint(1, 4)

    def dedoublonner(c):
        d: dict[int, dict] = {}
        for x in c:
            d.pop(x["id"], None)
            d[x["id"]] = x
        return list(d.values())

    def par_client(c):
        garde = set()
        for nom in {x["client"] for x in c}:
            siens = sorted((i for i, x in enumerate(c) if x["client"] == nom), key=lambda i: (-c[i]["jour"], c[i]["id"], i))
            garde |= set(siens[:k])
        return [x for i, x in enumerate(c) if i in garde]

    def cumul(c):
        total: dict[str, int] = {}
        sortie = []
        for x in c:
            if total.get(x["client"], 0) + x["montant"] <= plafond:
                total[x["client"]] = total.get(x["client"], 0) + x["montant"]
                sortie.append(x)
        return sortie

    def espacer(c):
        dernier: dict[str, int] = {}
        sortie = []
        for x in c:
            if x["ville"] not in dernier or abs(x["jour"] - dernier[x["ville"]]) >= ecart:
                dernier[x["ville"]] = x["jour"]
                sortie.append(x)
        return sortie

    def fusionner(c):
        sortie: list[dict] = []
        for x in c:
            if sortie and sortie[-1]["client"] == x["client"]:
                p = sortie[-1]
                sortie[-1] = {**p, "montant": p["montant"] + x["montant"], "jour": max(p["jour"], x["jour"])}
            else:
                sortie.append(x)
        return sortie

    return [
        (f"Retire les commandes dont le statut est « {s} ».", lambda c: [x for x in c if x["statut"] != s]),
        (f"Pour les commandes de {v}, baisse le montant de {pct} %, arrondi à l'entier inférieur.",
         lambda c: [{**x, "montant": x["montant"] * (100 - pct) // 100} if x["ville"] == v else x for x in c]),
        ("Si plusieurs commandes ont le même id, garde seulement la dernière de la liste, à la place qu'occupe cette dernière.",
         dedoublonner),
        (f"Pour chaque client, garde au plus {k} commande(s) : les plus récentes par jour, puis l'id le plus petit, puis la "
         "première dans la liste. Les commandes gardées restent dans leur ordre actuel.", par_client),
        (f"Parcours la liste dans l'ordre en tenant un cumul des montants par client. Saute une commande si elle ferait dépasser "
         f"{plafond} au cumul de son client ; une commande sautée ne compte pas dans le cumul.", cumul),
        (f"Parcours la liste dans l'ordre. Garde une commande si aucune commande de la même ville n'a encore été gardée, ou si son "
         f"jour s'écarte d'au moins {ecart} (dans un sens ou l'autre) de celui de la dernière gardée pour cette ville.", espacer),
        ("Fusionne les commandes voisines dans la liste qui ont le même client : l'id, la ville et le statut de la première, la "
         "somme des montants, le jour le plus grand. Une fusion peut en entraîner une autre avec la suivante.", fusionner),
        (f"Retire les commandes de moins de {seuil}.", lambda c: [x for x in c if x["montant"] >= seuil]),
        ("Trie par montant décroissant, puis par client dans l'ordre alphabétique inverse, puis par id croissant ; à égalité "
         "complète, garde l'ordre actuel.",
         lambda c: sorted(sorted(sorted(c, key=lambda x: x["id"]), key=lambda x: x["client"], reverse=True),
                          key=lambda x: -x["montant"])),
    ]


def _sortie(r: random.Random, niveau: int) -> tuple[str, Callable[[list[dict]], Any]]:
    def rang(c):
        t: dict[str, int] = {}
        for x in c:
            t[x["client"]] = t.get(x["client"], 0) + x["montant"]
        ordre = sorted(set(t.values()), reverse=True)
        return {n: ordre.index(m) + 1 for n, m in t.items()}

    def serie(c):
        t = {}
        for n in {x["client"] for x in c}:
            j = sorted({x["jour"] for x in c if x["client"] == n})
            best = run = 1
            for a, b in zip(j, j[1:]):
                run = run + 1 if b == a + 1 else 1
                best = max(best, run)
            t[n] = best
        return t

    simples = [("Renvoie la liste des id restants, dans l'ordre.", lambda c: [x["id"] for x in c]),
               ("Renvoie un dictionnaire client → somme des montants, sans les clients absents.",
                lambda c: {n: sum(x["montant"] for x in c if x["client"] == n) for n in {x["client"] for x in c}})]
    durs = [("Renvoie un dictionnaire client → rang de son total : 1 pour le plus grand ; les ex aequo partagent un rang et le rang "
             "suivant n'est pas sauté.", rang),
            ("Renvoie un dictionnaire client → longueur de sa plus longue suite de jours consécutifs (deux commandes le même jour "
             "comptent pour un seul jour).", serie)]
    if niveau >= 6:  # tous les résultats à la fois : une seule règle mal lue se voit
        voulus = durs if niveau == 6 else durs + simples
        return ("Renvoie une liste de " + str(len(voulus)) + " résultats, dans cet ordre : " + " ".join(f"({i + 1}) {t}" for i, (t, _) in enumerate(voulus)),
                lambda c: [f(c) for _, f in voulus])
    return r.choice(simples if niveau < 3 else simples + durs if niveau == 3 else durs)


PASSAGES = 4


def _traitement(niveau: int, graine: int, r: random.Random) -> tuple[str, str, list[list[Any]]]:
    if niveau < 6:
        return _tirer(niveau, graine, r)[:3]
    # Un bloc rejoué sans effet, ou une règle sautée qui n'aurait rien fait : ce tirage laisserait passer un programme qui les ignore.
    for _ in range(80):
        *epreuve, verifie = _tirer(niveau, graine, r)
        if verifie:
            return tuple(epreuve)
    raise RuntimeError(f"aucune épreuve de traitement vérifiable au niveau {niveau}, graine {graine}")


def _tirer(niveau: int, graine: int, r: random.Random) -> tuple[str, str, list[list[Any]], bool]:
    regles = _regles(r)
    n = {1: 1, 2: 2, 3: 4, 4: 6, 5: 8}.get(niveau, 9)
    choix = r.sample(regles[:3] + regles[7:] if niveau == 1 else regles, min(n, len(regles)))
    texte_sortie, sortie = _sortie(r, niveau)

    # Niveaux 6 et 7 : un bloc de règles rejoué, puis une règle qui dépend de la précédente. Bonsai réussissait neuf règles à la suite, il
    # suffit de les traduire une par une (2026-12-25). Le bloc contient la baisse de montant, sinon le rejouer ne changerait rien.
    bloc: tuple[int, int] | None = None
    saut: int | None = None
    if niveau >= 6:
        baisse = choix.index(regles[1])
        debut = min(max(0, baisse - r.randrange(3)), len(choix) - 3)
        bloc = (debut, debut + 2)
        if niveau >= 7:
            saut = r.choice([k for k in range(len(choix) - 1) if not {k, k + 1} & set(range(debut, debut + 3))])

    def appliquer(c, sans: int | None = None, boucler: bool = True, sauter: bool = True):
        c, i, sautee = copy.deepcopy(c), 0, None
        while i < len(choix):
            if bloc and i == bloc[0]:
                for _ in range(PASSAGES if boucler else 1):
                    avant = c
                    for j in range(bloc[0], bloc[1] + 1):
                        c = c if j == sans else choix[j][1](c)
                    if c == avant:
                        break
                i = bloc[1] + 1
                continue
            avant = c
            c = c if sans == i or sautee == i else choix[i][1](c)
            if sauter and i == saut and c == avant:
                sautee = i + 1
            i += 1
        return c

    variantes = [{"sans": i} for i in range(len(choix))] + ([{"boucler": False}] if bloc else []) + ([{"sauter": False}] if saut is not None else [])

    def reference(c):
        return sortie(appliquer(c))

    # Un entraînement où une règle ne change rien ne la vérifie pas : on tire jusqu'à ce que chacune compte au moins deux fois.
    cas: list[list[Any]] = [[[], reference([])]]
    utile = [0] * len(variantes)
    for essai in range(4000):
        if len(cas) >= 14 and min(utile) >= 2 or niveau >= 6 and essai == 400 and not min(utile):
            break
        c = _commandes(r, r.randint(4, 22))
        attendu, neuf = reference(c), False
        for i, variante in enumerate(variantes):
            if sortie(appliquer(c, **variante)) != attendu:
                neuf = neuf or utile[i] < 2
                utile[i] += 1
        if neuf or len(cas) < 14:
            cas.append([c, attendu])
    lignes = "\n".join(f"{i + 1}. {t}" for i, (t, _) in enumerate(choix))
    if bloc:
        lignes += (f"\n\nLes règles {bloc[0] + 1} à {bloc[1] + 1} forment un bloc : quand tu y arrives, applique-les dans l'ordre, puis recommence tout "
                   f"le bloc tant que le dernier passage a changé la liste, {PASSAGES} passages au plus en comptant le premier. Continue ensuite avec la suite.")
    if saut is not None:
        lignes += f"\nSi la règle {saut + 1} n'a rien changé à la liste, n'applique pas la règle {saut + 2}."
    exemple = _commandes(random.Random(graine), 3)
    enonce = (f"Écris en Python une fonction `resoudre(commandes)`. `commandes` est une liste de dictionnaires, par exemple :\n"
              f"{json.dumps(exemple, ensure_ascii=False)}\n\nApplique ces règles l'une après l'autre, dans cet ordre, chacune sur le "
              f"résultat de la précédente :\n{lignes}\n\nPuis : {texte_sortie}\n\nLa liste reçue et ses dictionnaires ne doivent pas être "
              "modifiés. N'utilise que la bibliothèque standard.")
    return enonce, "resoudre", cas, min(utile) >= 2


_CASSE: Any = object()


class _Erreur(Exception):
    pass


class _Langage:
    """Un petit langage tiré au sort : symboles, priorités et sens d'associativité. `executer` rend la liste des lignes affichées."""

    def __init__(self, r: random.Random, niveau: int):
        self.n = niveau
        syms = r.sample(["@", "#", "~", "%", "&", "!"], 3)
        ops = [("+", "addition", lambda a, b: a + b), ("-", "soustraction", lambda a, b: a - b), ("*", "multiplication", lambda a, b: a * b),
               (syms[0], "maximum des deux", max), (syms[1], "reste de la division entière, du signe du diviseur (comme en Python)", self._mod),
               (syms[2], "a fois 10 plus b", lambda a, b: a * 10 + b)]
        garde = {1: 2, 2: 4, 3: 5, 4: 6}.get(niveau, 6)
        self.ops = {s: (t, f) for s, t, f in ops[:garde]}
        ordre = list(self.ops)
        r.shuffle(ordre)
        # Deux ou trois rangs de priorité, sans rapport avec ceux qu'on apprend à l'école.
        k = 1 if niveau == 1 else 2 if niveau == 2 else 3
        self.rang = {s: i * k // len(ordre) for i, s in enumerate(ordre)}
        self.droite = {i: niveau >= 3 and r.random() < .5 for i in range(k)}
        m = r.sample(["pose", "soit", "mets", "note"], 1) + r.sample(["dis", "montre", "crie"], 1) + r.sample(["si", "quand", "cas"], 1) \
            + r.sample(["tant", "boucle", "repete"], 1) + r.sample(["fin", "stop", "ouf"], 1) + r.sample(["def", "recette", "tour"], 1) \
            + r.sample(["rends", "donne"], 1)
        self.sinon, self.casse, self.pour = r.choice(["sinon", "autrement"]), r.choice(["casse", "sors"]), r.choice(["pour", "chaque"])
        self.pose, self.dis, self.si, self.tant, self.fin, self.defi, self.rends = m

    @staticmethod
    def _mod(a: int, b: int) -> int:
        if b == 0:
            raise _Erreur("division")
        return a % b

    def regles(self) -> str:
        n, t = self.n, []
        t.append("Un programme est un texte, une instruction par ligne ; les lignes vides sont ignorées. Tous les éléments sont séparés "
                 "par des espaces. Les valeurs sont des entiers.")
        t.append(f"- `{self.dis} EXPR` ajoute la valeur de l'expression à la sortie.")
        if n >= 2:
            t.append(f"- `{self.pose} NOM EXPR` range la valeur dans la variable NOM (lettres minuscules).")
        if n >= 3:
            t.append(f"- `{self.si} EXPR` … `{self.fin}` : exécute le bloc si l'expression n'est pas nulle.")
            t.append(f"- `{self.tant} EXPR` … `{self.fin}` : répète le bloc tant que l'expression, réévaluée à chaque tour, est strictement positive. "
                     "Les blocs s'emboîtent.")
        if n >= 6:
            t.append(f"- `{self.sinon}`, seul sur sa ligne dans un bloc `{self.si}` : ce qui suit, jusqu'au `{self.fin}` de ce bloc, s'exécute quand "
                     "l'expression est nulle, à la place de ce qui précède.")
            t.append(f"- `{self.casse}` quitte aussitôt la boucle la plus proche qui l'entoure ; il n'apparaît que dans une boucle.")
        if n >= 7:
            t.append(f"- `{self.pour} NOM A B` … `{self.fin}` : A et B sont deux entiers ou variables, lus une seule fois. NOM vaut A, puis se "
                     "rapproche de B d'une unité à chaque tour, en montant ou en descendant, B compris. Modifier NOM dans le bloc ne change pas la suite "
                     "des valeurs. Après la boucle, NOM garde ce qu'il valait en dernier.")
        if n >= 4:
            t.append(f"- `{self.defi} NOM P1 P2 …` … `{self.fin}` définit une fonction (zéro paramètre ou plus). `{self.rends} EXPR` termine l'appel "
                     "et donne sa valeur ; sans lui, l'appel vaut 0. Un appel s'écrit `NOM ( EXPR , EXPR )` dans une expression.")
            t.append("  Une fonction voit ses paramètres et ses propres variables ; elle lit les variables globales mais ne les modifie "
                     "jamais : une affectation y crée une variable locale à l'appel. La récursion est permise.")
        t.append("Une expression combine des entiers" + (" et des variables" if n >= 2 else "") + " avec ces opérateurs :")
        for s, (nom, _) in self.ops.items():
            t.append(f"  `{s}` : {nom}")
        if len(set(self.rang.values())) > 1:
            groupes = [[s for s in self.ops if self.rang[s] == i] for i in range(max(self.rang.values()) + 1)]
            t.append("Priorités, de la plus faible à la plus forte : " + " ; puis ".join(" ".join(f"`{s}`" for s in g) for g in groupes if g)
                     + ". Ce ne sont pas les priorités habituelles.")
        t.append("À priorité égale, le calcul se fait de gauche à droite" + "".join(
            f", sauf pour {' '.join(f'`{s}`' for s in self.ops if self.rang[s] == i)} qui se fait de droite à gauche"
            for i, d in self.droite.items() if d and any(self.rang[s] == i for s in self.ops)) + ".")
        if n >= 2:
            t.append("Les parenthèses `(` et `)` groupent.")
        if n >= 5:
            t.append("Erreurs : lire une variable inconnue ajoute `ERREUR nom` à la sortie, un reste par zéro ajoute `ERREUR division`, un "
                     "appel avec un mauvais nombre d'arguments ajoute `ERREUR arguments` ; le programme s'arrête alors, en gardant ce qui "
                     "était déjà affiché. Ces trois messages sont des textes fixes : `ERREUR nom` s'écrit toujours ainsi, sans le nom de la "
                     "variable. Les arguments d'un appel sont évalués avant que leur nombre soit vérifié.")
        return "\n".join(t)

    # ── référence ────────────────────────────────────────────────────
    def executer(self, source: str, pas_max: int = 20000) -> list:
        lignes = [x.split() for x in source.splitlines() if x.strip()]
        sortie: list = []
        fonctions: dict[str, tuple[list[str], int, int]] = {}
        self.pas = 0

        def fin_de(i: int) -> int:
            p = 0
            for j in range(i, len(lignes)):
                if lignes[j][0] in (self.si, self.tant, self.defi, *([self.pour] if self.n >= 7 else [])):
                    p += 1
                elif lignes[j][0] == self.fin:
                    p -= 1
                    if p == 0:
                        return j
            raise AssertionError("bloc non fermé")

        def sinon_de(i: int, f: int) -> int:
            p = 0
            for j in range(i + 1, f):
                if lignes[j][0] in (self.si, self.tant, self.defi, self.pour):
                    p += 1
                elif lignes[j][0] == self.fin:
                    p -= 1
                elif lignes[j][0] == self.sinon and p == 0:
                    return j
            return f

        def valeur(jetons: list[str], env: dict, glob: dict) -> int:
            pos = 0

            def atome() -> int:
                nonlocal pos
                t = jetons[pos]
                pos += 1
                if t == "(":
                    v = niveau(0)
                    pos += 1
                    return v
                if t.lstrip("-").isdigit():
                    return int(t)
                if pos < len(jetons) and jetons[pos] == "(" and t in fonctions:
                    pos += 1
                    args = []
                    while jetons[pos] != ")":
                        args.append(niveau(0))
                        if jetons[pos] == ",":
                            pos += 1
                    pos += 1
                    params, a, b = fonctions[t]
                    if len(args) != len(params):
                        raise _Erreur("arguments")
                    r = bloc(a, b, dict(zip(params, args)), glob)
                    return 0 if r is None or r is _CASSE else r
                if t in env:
                    return env[t]
                if t in glob:
                    return glob[t]
                raise _Erreur("nom")

            def niveau(k: int) -> int:
                nonlocal pos
                if k > max(self.rang.values()):
                    return atome()
                g = niveau(k + 1)
                if self.droite.get(k):
                    if pos < len(jetons) and self.rang.get(jetons[pos]) == k:
                        s = jetons[pos]
                        pos += 1
                        return self.ops[s][1](g, niveau(k))
                    return g
                while pos < len(jetons) and self.rang.get(jetons[pos]) == k:
                    s = jetons[pos]
                    pos += 1
                    g = self.ops[s][1](g, niveau(k + 1))
                return g

            return niveau(0)

        def bloc(i: int, fin: int, env: dict, glob: dict):
            while i < fin:
                self.pas += 1
                if self.pas > pas_max:
                    raise RecursionError
                tete, reste = lignes[i][0], lignes[i][1:]
                if tete == self.dis:
                    sortie.append(valeur(reste, env, glob))
                elif tete == self.pose:
                    env[reste[0]] = valeur(reste[1:], env, glob)
                elif tete == self.rends:
                    return valeur(reste, env, glob)
                elif tete == self.defi:
                    f = fin_de(i)
                    fonctions[reste[0]] = (reste[1:], i + 1, f)
                    i = f
                elif tete in (self.si, self.tant):
                    f = fin_de(i)
                    if tete == self.si:
                        s = sinon_de(i, f) if self.n >= 6 else f
                        x = bloc(i + 1, s, env, glob) if valeur(reste, env, glob) != 0 else bloc(s + 1, f, env, glob)
                        if x is not None:
                            return x
                    else:
                        while valeur(reste, env, glob) > 0:
                            x = bloc(i + 1, f, env, glob)
                            if x is _CASSE:
                                break
                            if x is not None:
                                return x
                    i = f
                elif tete == self.casse and self.n >= 6:
                    return _CASSE
                elif tete == self.pour and self.n >= 7:
                    f = fin_de(i)
                    a, b = valeur(reste[1:2], env, glob), valeur(reste[2:3], env, glob)
                    for v in range(a, b + (1 if b >= a else -1), 1 if b >= a else -1):
                        env[reste[0]] = v
                        x = bloc(i + 1, f, env, glob)
                        if x is _CASSE:
                            break
                        if x is not None:
                            return x
                    i = f
                i += 1
            return None

        g: dict = {}
        try:
            bloc(0, len(lignes), g, g)
        except _Erreur as e:
            sortie.append(f"ERREUR {e}")
        return sortie

    # ── programmes d'essai ───────────────────────────────────────────
    def _expr(self, r: random.Random, noms: list[str], prof: int, appels: dict[str, int]) -> str:
        if prof == 0 or r.random() < .25:
            return r.choice(noms) if noms and r.random() < .5 else str(r.randint(0, 9))
        if appels and r.random() < .3:
            f, k = r.choice(sorted(appels.items()))
            return f"{f} ( " + " , ".join(self._expr(r, noms, prof - 1, {}) for _ in range(k)) + " )"
        e = f" {r.choice(list(self.ops))} ".join(self._expr(r, noms, prof - 1, appels) for _ in range(r.randint(2, 4)))
        return f"( {e} )" if self.n >= 2 and r.random() < .3 else e

    def programme(self, r: random.Random) -> str:
        l: list[str] = []
        noms: list[str] = []
        appels: dict[str, int] = {}
        e = lambda p=2: self._expr(r, noms, p, appels)
        if self.n == 1:
            return "\n".join(f"{self.dis} {e(1)}" for _ in range(r.randint(1, 3)))
        for v in r.sample(["a", "b", "c", "x"], 2):
            l.append(f"{self.pose} {v} {e(1)}")
            noms.append(v)
        if self.n >= 4:
            p = r.sample(["p", "q", "a"], 2)
            l += [f"{self.defi} f {p[0]} {p[1]}", f"{self.pose} b {p[0]} + 1", f"{self.si} {p[1]}",
                  f"{self.rends} f ( {p[0]} + {p[1]} , {p[1]} - 1 )" if r.random() < .6 else f"{self.rends} {p[1]} * b", self.fin,
                  f"{self.rends} b - {p[0]} * 2" if r.random() < .8 else f"{self.dis} b", self.fin]
        if self.n >= 4:
            # Un second paramètre petit et positif : la récursion se termine.
            l.append(f"{self.dis} f ( {r.randint(0, 9)} , {r.randint(0, 5)} )")
            if "b" in noms or self.n >= 5:
                l.append(f"{self.dis} b")
        if self.n >= 3:
            l += [f"{self.pose} i {r.randint(1, 5)}", f"{self.tant} i", f"{self.pose} i i - 1", f"{self.si} {e(1)}", f"{self.dis} {e()}",
                  self.fin, f"{self.pose} {r.choice(noms)} {e(1)}", self.fin]
        if self.n >= 6:
            l += [f"{self.pose} j {r.randint(2, 6)}", f"{self.tant} j", f"{self.pose} j j - 1", f"{self.si} j - {r.randint(0, 3)}", f"{self.dis} {e(1)}",
                  self.sinon, f"{self.pose} {r.choice(noms)} {e(1)}", *([self.casse] if r.random() < .6 else []), f"{self.dis} j", self.fin,
                  f"{self.dis} {e(1)}", self.fin]
        if self.n >= 7:
            l += [f"{self.pour} k {r.randint(0, 6)} {r.choice([str(r.randint(0, 6)), 'j'])}", f"{self.dis} k", f"{self.si} f ( k , 1 ) - {r.randint(0, 9)}",
                  f"{self.pose} k {e(1)}", self.sinon, *([self.casse] if r.random() < .5 else [f"{self.dis} k"]), self.fin, self.fin, f"{self.dis} k"]
        l += [f"{self.dis} {e()}" for _ in range(3)]
        if self.n >= 5 and r.random() < .6:
            l.insert(r.randint(len(l) - 3, len(l)), r.choice([f"{self.dis} 4 * zz", f"{self.dis} f ( 1 )", f"{self.dis} f ( 1 , zz , 3 )",
                                                             f"{self.dis} 7 {list(self.ops)[4]} ( 3 - 3 )"]))
        return "\n".join(l)


def _langage(niveau: int, graine: int, r: random.Random) -> tuple[str, str, list[list[Any]]]:
    lang = _Langage(r, niveau)
    cas: list[list[Any]] = []
    vus: set[str] = set()
    for _ in range(600):
        if len(cas) >= 16:
            break
        p = lang.programme(r)
        try:
            s = lang.executer(p)
        except (RecursionError, AssertionError):
            continue
        # Les valeurs énormes ne vérifient que la patience ; une sortie déjà vue ne vérifie rien.
        if any(isinstance(x, int) and abs(x) > 10**15 for x in s) or str(s) in vus or len(s) > 60:
            continue
        if niveau < 5 and any(isinstance(x, str) for x in s):   # une erreur que l'énoncé de ce niveau n'explique pas
            continue
        vus.add(str(s))
        cas.append([p, s])
    ex = cas.pop(0)
    enonce = ("Écris en Python une fonction `executer(programme)` qui interprète le petit langage décrit ici. Elle reçoit le programme "
              "(une chaîne) et renvoie la liste de ce qu'il affiche, dans l'ordre" + (" (des entiers, et une chaîne pour une erreur)" if niveau >= 5 else
              " (des entiers)") + f".\n\n{lang.regles()}\n\nExemple. Ce programme :\n{ex[0]}\nrenvoie {json.dumps(ex[1], ensure_ascii=False)}\n\n"
              "N'utilise que la bibliothèque standard, sans `eval` ni `exec`.")
    return enonce, "executer", cas


_TEST = '''import copy, json, pathlib
from solution import {f} as f
def test_cas():
    for entree, attendu in json.loads(pathlib.Path("cas.json").read_text(encoding="utf-8")):
        recu = copy.deepcopy(entree)
        obtenu = f(recu)
        assert recu == entree, "entrée modifiée"
        obtenu = json.loads(json.dumps(obtenu))
        assert obtenu == attendu, f"attendu {{str(attendu)[:80]}}, obtenu {{str(obtenu)[:80]}}"
'''


def _juger(fonction: str, cas: list[list[Any]]) -> Callable[[str, Any], Verdict]:
    def juger(texte: str, _monde: Any) -> Verdict:
        from backend.benchmark_suite.qualif.bac_a_sable import ecrire_fichiers, executer_tests

        code = code_python(texte)
        if f"def {fonction}" not in code:
            return Verdict(False, f"pas de fonction `{fonction}` lisible")
        with tempfile.TemporaryDirectory(prefix="echelle-") as d:
            # Aller-retour JSON : les clés deviennent des chaînes des deux côtés, l'accent des noms est gardé.
            ecrire_fichiers(Path(d), {"solution.py": code, "cas.json": json.dumps(cas, ensure_ascii=False),
                                      "test_cache.py": _TEST.format(f=fonction)})
            r = executer_tests(Path(d))
        if r["total"] and r["passes"] == r["total"]:
            return Verdict(True)
        if r["delai_depasse"]:
            return Verdict(False, "le programme ne finit pas")
        fautes = [str(x.get("erreur", "")) for x in r["tests"] if not x.get("ok")]
        return Verdict(False, (fautes[0] if fautes else r["stderr"] or "tests non exécutés")[:200])
    return juger


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("code", niveau, graine)
    enonce, f, cas = (_langage if graine % 2 else _traitement)(niveau, graine, r)
    return Epreuve("code", niveau, graine, [{"role": "user", "content": enonce + "\n\nDonne le code complet dans un seul bloc ```python."}],
                   _juger(f, cas), max_jetons=6000 if niveau < 4 else 8000, fenetre=16384, detail={"famille": "langage" if graine % 2 else "traitement"})
