"""Extraire une valeur JSON d'une réponse de modèle — sans gloutonnerie.

Un extracteur glouton (`\\{.*\\}` en DOTALL) a noté 0/5 des objets parfaits
dans ce projet (CLAUDE.md, « ni un échec sur parole ») : entre la première
accolade d'un exemple et la dernière d'une autre, il n'y a pas de JSON. On
décode donc à partir de chaque ouvrant avec `raw_decode`, qui s'arrête à la
fin de la première valeur complète, et l'on préfère un bloc ```json
explicite quand le modèle en a écrit un.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

_BLOC = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.DOTALL)


def _candidats(texte: str) -> list[str]:
    blocs = [b.strip() for b in _BLOC.findall(texte)]
    return blocs + [texte]


def extraire_json(texte: str, type_attendu: type = dict) -> Optional[Any]:
    """La première valeur JSON du type attendu (`dict` ou `list`), ou None.
    Les blocs ```json passent avant le texte libre ; dans un même texte,
    la plus longue valeur décodée du bon type l'emporte (un exemple court
    cité en prose ne masque pas la réponse)."""
    decodeur = json.JSONDecoder()
    ouvrant = "{" if type_attendu is dict else "["
    for texte_c in _candidats(texte or ""):
        meilleure: Optional[tuple[int, Any]] = None
        for m in re.finditer(re.escape(ouvrant), texte_c):
            try:
                valeur, fin = decodeur.raw_decode(texte_c, m.start())
            except ValueError:
                continue
            if isinstance(valeur, type_attendu):
                longueur = fin - m.start()
                if meilleure is None or longueur > meilleure[0]:
                    meilleure = (longueur, valeur)
        if meilleure is not None:
            return meilleure[1]
    return None


_BLOC_CODE = re.compile(r"```(?:python|py|Python)?\s*\n(.*?)```", re.DOTALL)


def extraire_code(texte: str) -> Optional[str]:
    """Le bloc de code Python **qui compile**, le plus long d'abord — un
    extracteur qui prenait le plus long bloc sans vérifier qu'il compile a
    déjà produit un faux échec ici (CLAUDE.md)."""
    blocs = sorted((b.strip("\n") for b in _BLOC_CODE.findall(texte or "")), key=len, reverse=True)
    for b in blocs:
        try:
            compile(b, "<reponse>", "exec")
            return b
        except SyntaxError:
            continue
    brut = (texte or "").strip()
    if brut and not blocs:
        try:
            compile(brut, "<reponse>", "exec")
            return brut
        except SyntaxError:
            return None
    return None
