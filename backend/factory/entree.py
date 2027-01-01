"""Entrée en langage naturel : une phrase devient un travail.

Reprise de ce que le mode autonome offrait (« décris ce que tu veux »),
sans son interpréteur heuristique : le domaine, la complexité et les agents
probables que cet interpréteur devinait sont le métier des rôles
(SPEC_WRITER écrit la spécification, le routeur choisit les modèles). Ici
on ne résout que ce qui est **déterministe** — le projet visé et un titre —
et on refuse de deviner le reste.

**Le projet ne se devine pas.** Aucun nom reconnu, ou plusieurs : on rend
les candidats et l'appelant demande, au lieu de choisir un workspace où le
travail écrira. Se tromper de projet, c'est écrire dans le mauvais dossier.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

TITRE_MAX = 80


def _norme(texte: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", sans_accent.lower()).strip()


def projets_cites(phrase: str, projets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les projets dont le nom apparaît, en mots entiers, dans la phrase.
    Un nom d'un seul caractère ne compte pas (trop de faux positifs)."""
    cible = f" {_norme(phrase)} "
    trouves = []
    for p in projets:
        nom = _norme(p.get("name") or "")
        if len(nom) >= 2 and f" {nom} " in cible:
            trouves.append(p)
    # « Hermes OS » contient « Hermes » : le nom emboîté dans un autre nom cité
    # n'est pas une seconde citation. Deux projets distincts le restent.
    noms = {p["id"]: _norme(p["name"]) for p in trouves}
    return [p for p in trouves
            if not any(q["id"] != p["id"] and f" {noms[p['id']]} " in f" {noms[q['id']]} "
                       and noms[p["id"]] != noms[q["id"]] for q in trouves)]


def titre_de(phrase: str) -> str:
    premiere = re.split(r"(?<=[.!?])\s|\n", phrase.strip(), maxsplit=1)[0].strip()
    if len(premiere) <= TITRE_MAX:
        return premiere
    return premiere[:TITRE_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "…"


class ProjetAmbigu(LookupError):
    def __init__(self, candidats: list[dict[str, Any]]) -> None:
        super().__init__("projet non identifié" if not candidats else "plusieurs projets cités")
        self.candidats = candidats


def resoudre(phrase: str, projets: list[dict[str, Any]], projet_id: str = "") -> dict[str, Any]:
    """`{titre, demande, projet_id}` ou `ProjetAmbigu` avec les candidats
    (les projets autorisés, pour que l'opérateur en choisisse un)."""
    if not phrase.strip():
        raise ValueError("phrase vide")
    if projet_id:
        if not any(p["id"] == projet_id for p in projets):
            raise ProjetAmbigu(projets)
        choisi = projet_id
    else:
        cites = projets_cites(phrase, projets)
        if len(cites) != 1:
            raise ProjetAmbigu(cites or projets)
        choisi = cites[0]["id"]
    return {"titre": titre_de(phrase), "demande": phrase.strip(), "projet_id": choisi}
