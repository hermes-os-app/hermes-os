"""Compétence « relecture » : trouver les défauts semés dans un module, sans en inventer.

Chaque fonction dit ce qu'elle doit faire. Un défaut est une ligne changée à la main, classée par finesse (1 évident, 3 subtil).
Le niveau monte avec le nombre de fonctions à lire, la finesse, et le nombre de défauts ; une épreuve sur cinq est saine. La
réponse recopie exactement les lignes fausses : signaler une ligne juste coûte autant que manquer un défaut.
"""
from __future__ import annotations

import re
from typing import Any

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, hasard

#: (source, [(ligne juste, ligne fausse, finesse)]). Chaque ligne juste apparaît une seule fois dans sa fonction.
FONCTIONS: list[tuple[str, list[tuple[str, str, int]]]] = [
    ('''def moyenne(valeurs):
    """Moyenne des valeurs ; 0.0 si la liste est vide."""
    if not valeurs:
        return 0.0
    return sum(valeurs) / len(valeurs)''', [
        ("    return sum(valeurs) / len(valeurs)", "    return sum(valeurs) / (len(valeurs) - 1)", 1),
        ("    return sum(valeurs) / len(valeurs)", "    return sum(valeurs) // len(valeurs)", 2)]),
    ('''def chercher(tries, cible):
    """Indice de `cible` dans la liste triée `tries`, ou -1."""
    bas, haut = 0, len(tries) - 1
    while bas <= haut:
        milieu = (bas + haut) // 2
        if tries[milieu] == cible:
            return milieu
        if tries[milieu] < cible:
            bas = milieu + 1
        else:
            haut = milieu - 1
    return -1''', [
        ("    while bas <= haut:", "    while bas < haut:", 2),
        ("        if tries[milieu] < cible:", "        if tries[milieu] > cible:", 1),
        ("    bas, haut = 0, len(tries) - 1", "    bas, haut = 0, len(tries)", 3)]),
    ('''def fusionner(intervalles):
    """Fusionne les intervalles (début, fin) qui se touchent ou se recouvrent ; rend une liste triée."""
    sortie = []
    for debut, fin in sorted(intervalles):
        if sortie and debut <= sortie[-1][1]:
            sortie[-1] = (sortie[-1][0], max(sortie[-1][1], fin))
        else:
            sortie.append((debut, fin))
    return sortie''', [
        ("            sortie[-1] = (sortie[-1][0], max(sortie[-1][1], fin))", "            sortie[-1] = (sortie[-1][0], fin)", 3),
        ("        if sortie and debut <= sortie[-1][1]:", "        if sortie and debut < sortie[-1][1]:", 2),
        ("    for debut, fin in sorted(intervalles):", "    for debut, fin in intervalles:", 1)]),
    ('''class Cache:
    """Garde les `taille` dernières clés utilisées ; lire ou écrire une clé compte comme une utilisation."""

    def __init__(self, taille):
        self.taille = taille
        self.donnees = {}

    def lire(self, cle, defaut=None):
        if cle not in self.donnees:
            return defaut
        valeur = self.donnees.pop(cle)
        self.donnees[cle] = valeur
        return valeur

    def ecrire(self, cle, valeur):
        self.donnees.pop(cle, None)
        self.donnees[cle] = valeur
        while len(self.donnees) > self.taille:
            del self.donnees[next(iter(self.donnees))]''', [
        ("        valeur = self.donnees.pop(cle)", "        valeur = self.donnees.get(cle)", 3),
        ("        while len(self.donnees) > self.taille:", "        while len(self.donnees) >= self.taille:", 2),
        ("            del self.donnees[next(iter(self.donnees))]", "            del self.donnees[next(reversed(self.donnees))]", 2)]),
    ('''def solde(operations, decouvert=0):
    """Applique les opérations dans l'ordre. Un retrait qui ferait passer le solde sous `-decouvert` est refusé et ignoré."""
    total = 0
    for genre, montant in operations:
        if genre == "depot":
            total += montant
        elif total - montant >= -decouvert:
            total -= montant
    return total''', [
        ("        elif total - montant >= -decouvert:", "        elif total - montant >= decouvert:", 2),
        ("        elif total - montant >= -decouvert:", "        elif total - montant > -decouvert:", 3),
        ("            total += montant", "            total = montant", 1)]),
    ('''def ajouter_evenement(evenement, journal=None):
    """Ajoute l'événement au journal donné, ou à un nouveau journal, et rend ce journal."""
    if journal is None:
        journal = []
    journal.append(evenement)
    return journal''', [
        ("    return journal", "    return journal.append(evenement)", 1),
        ("    if journal is None:", "    if not journal:", 3)]),
    ('''def est_bissextile(annee):
    """Une année est bissextile si elle est divisible par 4 mais pas par 100, ou si elle est divisible par 400."""
    return annee % 4 == 0 and (annee % 100 != 0 or annee % 400 == 0)''', [
        ("    return annee % 4 == 0 and (annee % 100 != 0 or annee % 400 == 0)",
         "    return annee % 4 == 0 and annee % 100 != 0 and annee % 400 == 0", 1),
        ("    return annee % 4 == 0 and (annee % 100 != 0 or annee % 400 == 0)",
         "    return annee % 4 == 0 and (annee % 100 != 0 or annee % 200 == 0)", 2)]),
    ('''def decouper(elements, taille):
    """Découpe la liste en morceaux de `taille` éléments ; le dernier peut être plus court."""
    return [elements[i:i + taille] for i in range(0, len(elements), taille)]''', [
        ("    return [elements[i:i + taille] for i in range(0, len(elements), taille)]",
         "    return [elements[i:i + taille] for i in range(0, len(elements) - taille, taille)]", 2),
        ("    return [elements[i:i + taille] for i in range(0, len(elements), taille)]",
         "    return [elements[i:i + taille - 1] for i in range(0, len(elements), taille)]", 1)]),
    ('''def chemin_court(graphe, depart, arrivee):
    """Nombre minimal d'arêtes entre deux sommets d'un graphe orienté {sommet: voisins}, ou None."""
    file, vus = [(depart, 0)], {depart}
    while file:
        sommet, distance = file.pop(0)
        if sommet == arrivee:
            return distance
        for voisin in graphe.get(sommet, ()):
            if voisin not in vus:
                vus.add(voisin)
                file.append((voisin, distance + 1))
    return None''', [
        ("        sommet, distance = file.pop(0)", "        sommet, distance = file.pop()", 3),
        ("                file.append((voisin, distance + 1))", "                file.append((voisin, distance))", 1)]),
    ('''def reessayer(action, essais, attendre):
    """Appelle `action` au plus `essais` fois, en attendant après une OSError ; relance la dernière, et laisse passer toute autre erreur aussitôt."""
    for numero in range(1, essais + 1):
        try:
            return action()
        except OSError:
            if numero == essais:
                raise
            attendre(2 ** numero)''', [
        ("            if numero == essais:", "            if numero > essais:", 3),
        ("    for numero in range(1, essais + 1):", "    for numero in range(1, essais):", 2)]),
    ('''def compter_mots(texte):
    """Nombre d'apparitions de chaque mot, sans tenir compte des majuscules."""
    compte = {}
    for mot in texte.lower().split():
        compte[mot] = compte.get(mot, 0) + 1
    return compte''', [
        ("        compte[mot] = compte.get(mot, 0) + 1", "        compte[mot] = compte.get(mot, 1) + 1", 2),
        ("    for mot in texte.lower().split():", "    for mot in texte.split():", 1)]),
    ('''def transposer(matrice):
    """Échange lignes et colonnes d'une matrice rectangulaire."""
    lignes, colonnes = len(matrice), len(matrice[0])
    sortie = [[0] * lignes for _ in range(colonnes)]
    for i in range(lignes):
        for j in range(colonnes):
            sortie[j][i] = matrice[i][j]
    return sortie''', [
        ("    sortie = [[0] * lignes for _ in range(colonnes)]", "    sortie = [[0] * lignes] * colonnes", 3),
        ("    sortie = [[0] * lignes for _ in range(colonnes)]", "    sortie = [[0] * colonnes for _ in range(lignes)]", 2)]),
    ('''def retirer_vides(lignes):
    """Rend une nouvelle liste sans les lignes vides ou faites d'espaces ; la liste reçue ne change pas."""
    sortie = list(lignes)
    for i in range(len(sortie) - 1, -1, -1):
        if not sortie[i].strip():
            del sortie[i]
    return sortie''', [
        ("    sortie = list(lignes)", "    sortie = lignes", 3),
        ("    for i in range(len(sortie) - 1, -1, -1):", "    for i in range(len(sortie) - 1, 0, -1):", 3),
        ("        if not sortie[i].strip():", "        if not sortie[i]:", 2)]),
    ('''def autorise(utilisateur, dossier, droits):
    """Vrai si l'utilisateur est administrateur, ou s'il est actif et que le dossier figure dans ses droits."""
    if utilisateur["admin"]:
        return True
    return utilisateur["actif"] and dossier in droits.get(utilisateur["nom"], [])''', [
        ('    return utilisateur["actif"] and dossier in droits.get(utilisateur["nom"], [])',
         '    return utilisateur["actif"] or dossier in droits.get(utilisateur["nom"], [])', 2),
        ('    if utilisateur["admin"]:', '    if utilisateur["actif"]:', 1)]),
    ('''def arrondir_prix(centimes):
    """Arrondit au multiple de 5 centimes le plus proche ; un écart égal va vers le haut (jamais le cas avec des entiers)."""
    return 5 * ((centimes + 2) // 5)''', [
        ("    return 5 * ((centimes + 2) // 5)", "    return 5 * ((centimes + 3) // 5)", 3),
        ("    return 5 * ((centimes + 2) // 5)", "    return 5 * (centimes // 5)", 1)]),
    ('''def plus_longue_montee(valeurs):
    """Longueur de la plus longue suite de valeurs voisines strictement croissantes ; 0 pour une liste vide."""
    if not valeurs:
        return 0
    meilleure = courante = 1
    for precedente, valeur in zip(valeurs, valeurs[1:]):
        courante = courante + 1 if valeur > precedente else 1
        meilleure = max(meilleure, courante)
    return meilleure''', [
        ("        courante = courante + 1 if valeur > precedente else 1", "        courante = courante + 1 if valeur > precedente else 0", 3),
        ("        courante = courante + 1 if valeur > precedente else 1", "        courante = courante + 1 if valeur >= precedente else 1", 2),
        ("    return meilleure", "    return courante", 2)]),
]

#: Défaut réparti sur deux lignes : désigner la seconde est aussi juste. Lue par `get`, la clé reste à sa place, et c'est la réécriture qui
#: ne la déplace pas. Mistral, Heretic et Inkling la citaient, comptés faux (2026-12-27).
EQUIVALENTES = {"valeur = self.donnees.get(cle)": "self.donnees[cle] = valeur"}

#: niveau → (fonctions affichées, finesses admises, défauts semés)
PALIERS = {1: (2, (1,), 1), 2: (4, (2,), 1), 3: (8, (2, 3), 2), 4: (12, (3,), 3), 5: (16, (2, 3), 5), 6: (16, (3,), 6), 7: (16, (3,), 9)}


#: « Défaut : » puis la ligne recopiée, à la suite ou dans un bloc de code dessous ; puce, gras et numéro (« Défaut 2 : ») tolérés.
_DEFAUT = re.compile(r"^[ \t>*_\-\d.]*d[ée]fauts?[ \t]*\d*[ \t*_]*:[ \t*_]*(?:\n?[ \t]*```\w*[ \t]*\n)?(.*)$", re.I | re.M)


def _serre(ligne: str) -> str:
    return re.sub(r"[\s`]", "", ligne)


def _cite(donne: str, juste: str, fausse: str) -> bool:
    """`donne` recopie-t-elle la ligne fausse ? Contenue et non égale : un numéro ou une explication à côté n'y change rien."""
    d, j, f = _serre(donne), _serre(juste), _serre(fausse)
    # « 0, len(tries) » est le début de « 0, len(tries) - 1 » : recopier la ligne corrigée ne montre pas le défaut.
    return f in (d.replace(j, "") if f in j else d)


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("relecture", niveau, graine)
    n, finesses, defauts = PALIERS[niveau]
    # Un code sans défaut sur quatre, à une place connue : au hasard, une passe courte n'en voyait aucun ou n'en voyait que.
    sain = niveau >= 2 and (graine + niveau) % 4 == 3
    capables = [i for i, (_, m) in enumerate(FONCTIONS) if any(f in finesses for _, _, f in m)]
    touchees = [] if sain else r.sample(capables, defauts)
    autres = r.sample([i for i in range(len(FONCTIONS)) if i not in touchees], n - len(touchees))
    ordre = touchees + autres
    r.shuffle(ordre)
    lignes: list[str] = []
    voulu: list[tuple[str, str]] = []
    for i in ordre:
        source, mutations = FONCTIONS[i]
        corps = source.split("\n")
        if i in touchees:
            juste, fausse, _ = r.choice([m for m in mutations if m[2] in finesses])
            k = corps.index(juste)
            corps[k] = fausse
            voulu.append((juste.strip(), fausse.strip()))
        lignes += corps + ["", ""]
    module = "\n".join(f"{i + 1:>3} | {x}" for i, x in enumerate(lignes[:-2]))
    enonce = ("Relis ce module Python. Chaque fonction doit faire exactement ce que dit sa documentation. Le module peut contenir zéro, un ou "
              "plusieurs défauts ; un défaut est une ligne fausse, qu'il suffirait de corriger. Le style, la vitesse et les cas que la documentation "
              f"n'évoque pas ne sont pas des défauts.\n\n{module}\n\nTermine par la liste des défauts, un par ligne : « Défaut : » suivi "
              "de la ligne fausse, recopiée telle qu'elle est dans le module. S'il n'y en a pas, termine par « Défaut : aucun ».")

    def juger(texte: str, _monde: Any) -> Verdict:
        donne = [d.strip() for d in _DEFAUT.findall(texte) if _serre(d)]
        if not donne:
            return Verdict(False, "aucune ligne « Défaut : »")
        cites = [d for d in donne if not re.match(r"[\W_]*aucun", d, re.I)]

        def vise(d: str, j: str, f: str) -> bool:
            return _cite(d, j, f) or (f in EQUIVALENTES and _serre(EQUIVALENTES[f]) in _serre(d))

        manques = [f for j, f in voulu if not any(vise(d, j, f) for d in cites)]
        en_trop = [d for d in cites if not any(vise(d, j, f) for j, f in voulu)]
        ok = not manques and not en_trop
        return Verdict(ok, "" if ok else f"manqués : {manques or 'aucun'} ; en trop : {[d[:80] for d in en_trop] or 'aucun'}")
    return Epreuve("relecture", niveau, graine, [{"role": "user", "content": enonce}], juger, max_jetons=6000 if niveau < 4 else 8000,
                   fenetre=16384, detail={"defauts": len(voulu)})
