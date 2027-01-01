"""Lire, additionner et écrire une quantité de cuisine : « 500 g » et « 1 kg » font « 1,5 kg », pas « 500 g + 1 kg »."""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

#: Unité dite, unité de compte (g, ml ou pièce), facteur.
_UNITES = {"g": ("g", 1), "gr": ("g", 1), "gramme": ("g", 1), "kg": ("g", 1000), "kilo": ("g", 1000), "ml": ("ml", 1), "cl": ("ml", 10),
           "dl": ("ml", 100), "l": ("ml", 1000), "litre": ("ml", 1000)}
_FRACTIONS = {"un demi": "0.5", "une demi": "0.5", "demi": "0.5", "½": "0.5", "¼": "0.25", "¾": "0.75", "une": "1", "un": "1", "deux": "2",
              "trois": "3", "quatre": "4", "cinq": "5", "six": "6", "dix": "10", "douze": "12"}
_NOMBRE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(?:x\s*)?([^\W\d_]*)\.?(?:\s+(?:de |d['’])?(.*))?$")
_DANS_LE_NOM = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|cl|ml|l)\b", re.I)
_VIDES = frozenset("de du des la le les un une au aux a en et l d".split())

Quantite = tuple[float, str]


def plat(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower().replace("œ", "oe")) if unicodedata.category(c) != "Mn")


def cle(nom: str) -> frozenset[str]:
    """Ce qui fait qu'un article en est un autre : « Des carottes » et « carotte », sans la taille ni l'ordre des mots."""
    sans = _DANS_LE_NOM.sub(" ", plat(nom))
    return frozenset(m if len(m) < 4 else re.sub(r"(?<!s)[sx]$", "", m) for m in re.findall(r"[a-z]+", sans) if m not in _VIDES)


def lire(texte: str) -> Optional[Quantite]:
    t = plat(str(texte or "")).strip()
    for mot, n in _FRACTIONS.items():
        if t == mot or t.startswith((mot + " ", mot + "-")):
            t = f"{n} {t[len(mot):].strip(' -')}".strip()
            break
    if not (m := _NOMBRE.match(t)):
        return None
    n, unite = float(m[1].replace(",", ".")), re.sub(r"s$", "", m[2])
    if n <= 0:
        return None
    if unite in _UNITES:
        genre, facteur = _UNITES[unite]
        return n * facteur, genre
    return n, " ".join(x for x in (m[2], m[3] or "") if x).strip()


def dans_le_nom(nom: str) -> Optional[Quantite]:
    """La taille du paquet écrite dans l'article : « Coquillettes 500 g »."""
    return lire(f"{m[1]} {m[2]}") if (m := _DANS_LE_NOM.search(nom)) else None


def ecrire(q: Quantite) -> str:
    n, unite = q

    def nombre(v: float) -> str:
        return f"{round(v, 2):g}".replace(".", ",")
    if unite == "g":
        return f"{nombre(n / 1000)} kg" if n >= 1000 else f"{nombre(n)} g"
    if unite == "ml":
        return f"{nombre(n / 1000)} L" if n >= 1000 else f"{nombre(n / 10)} cl"
    return f"{nombre(n)} {unite}".strip()


def additionner(textes: list[str]) -> str:
    """Ce qui se compte ensemble s'additionne ; le reste s'écrit à côté."""
    sommes: dict[str, float] = {}
    autres: list[str] = []
    for t in filter(None, (str(x or "").strip() for x in textes)):
        q = lire(t)
        if q is None:
            autres.append(t) if t not in autres else None
        else:
            unite = q[1] if q[1] in ("g", "ml") else re.sub(r"s$", "", q[1])
            sommes[unite] = sommes.get(unite, 0) + q[0]
    return " + ".join([*(ecrire((n, u + "s" if u and n > 1 and u not in ("g", "ml") and " " not in u else u)) for u, n in sommes.items()), *autres])


def multiplier(texte: str, facteur: float) -> str:
    q = lire(texte)
    if q is None:
        return texte
    n = q[0] * facteur
    # On n'achète pas un oignon et demi.
    return ecrire((n if q[1] in ("g", "ml") else max(1, round(n + 0.24)), q[1]))


def ajuster(texte: str, sens: int) -> str:
    """Un cran de plus ou de moins, à la taille de ce qui se compte."""
    n, unite = lire(texte) or (1.0, "")
    pas = (100 if n < 1000 else 500) if unite == "g" else (250 if n < 1000 else 1000) if unite == "ml" else 1
    if sens < 0 and unite == "g" and n == 1000:
        pas = 100
    return ecrire((max(pas, n + sens * pas), unite))
