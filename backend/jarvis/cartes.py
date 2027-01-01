"""Ce que Jarvis peut afficher : un catalogue fermé de cartes, jamais du code ni du HTML.

Le principe vient d'A2UI : le serveur décrit, le téléphone rend avec ses propres composants, et une carte hors catalogue
n'existe pas. Le seul point qui touche à la sécurité est l'adresse d'une action : une page lue sur le web ne doit pas
pouvoir glisser un `javascript:` ou un `file:` derrière un bouton.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional
from urllib.parse import urlparse

GENRES = frozenset({"sources", "lien", "meteo", "minuteur", "rappel", "note", "liste", "agenda", "itineraire", "appel",
                    "sms", "texte", "page", "souvenirs", "point", "pc"})
ACTIONS = frozenset({"ouvrir", "lire", "pc", "annuler", "fermer_pc"})
_SCHEMAS = frozenset({"http", "https", "tel", "sms"})


class CarteInvalide(ValueError):
    pass


def adresse_sure(url: str) -> bool:
    p = urlparse(url)
    return p.scheme in _SCHEMAS and (bool(p.netloc) or p.scheme in ("tel", "sms"))


def action(libelle: str, genre: str, *, url: str = "", ident: str = "") -> dict[str, str]:
    if genre not in ACTIONS:
        raise CarteInvalide(f"action hors catalogue : {genre}")
    if url and not adresse_sure(url):
        raise CarteInvalide(f"adresse refusée : {url[:80]}")
    return {"libelle": libelle, "genre": genre, "url": url, "id": ident}


def carte(genre: str, titre: str, lignes: Iterable[str] = (), actions: Iterable[dict[str, str]] = (),
          corps: str = "", fin_a: Optional[float] = None, repliee: bool = False) -> dict[str, Any]:
    if genre not in GENRES:
        raise CarteInvalide(f"carte hors catalogue : {genre}")
    c: dict[str, Any] = {"genre": genre, "titre": titre, "lignes": [str(x) for x in lignes], "actions": list(actions)}
    if corps:
        c["corps"] = corps
    if fin_a is not None:
        c["fin_a"] = fin_a
    if repliee:
        c["repliee"] = True
    return c
