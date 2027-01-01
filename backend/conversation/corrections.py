"""Ce que l'opérateur a corrigé une fois ne se recorrige pas (2026-12-24).

Une correction est une phrase courte, écrite ou acceptée par lui, relue au début de chaque conversation. Elle n'est jamais tirée toute
seule d'un message : un modèle qui devine une préférence en invente. Et l'agent qui en propose une attend un accord (`chat.retenir`) :
une page web qui lui en soufflerait une s'installerait sinon dans toutes les conversations à venir.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Optional

TEXTE_MAX = 300
#: Au-delà, plus personne ne les applique : le modèle les lit comme du bruit, et chaque conversation les paie.
ACTIVES_MAX = 20
_verrou = threading.RLock()


def _fichier():
    from backend.core import etat

    return etat.chemin("conversation", "corrections.json")


def lister(projet_id: Optional[str] = None) -> list[dict[str, Any]]:
    """`projet_id` : celles qui valent là, c'est-à-dire celles de partout et celles de ce projet."""
    try:
        lignes = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [c for c in lignes if projet_id is None or c["projet_id"] in ("", projet_id)]


def _ecrire(lignes: list[dict[str, Any]]) -> None:
    f = _fichier()
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps(lignes, ensure_ascii=False, indent=1), encoding="utf-8")
    provisoire.replace(f)


def retenir(texte: str, *, projet_id: str = "") -> dict[str, Any]:
    propre = " ".join(str(texte or "").split())
    if not propre:
        raise ValueError("écris ce qu'il faut retenir")
    if len(propre) > TEXTE_MAX:
        raise ValueError(f"une correction tient en {TEXTE_MAX} caractères")
    with _verrou:
        lignes = lister()
        meme = next((c for c in lignes if c["texte"].lower() == propre.lower() and c["projet_id"] == projet_id), None)
        if meme:
            return meme
        if len(lister(projet_id)) >= ACTIVES_MAX:
            raise ValueError(f"{ACTIVES_MAX} corrections sont déjà retenues : oublies-en une d'abord")
        c = {"id": f"corr_{uuid.uuid4().hex[:10]}", "texte": propre, "projet_id": projet_id, "cree": time.time()}
        _ecrire([*lignes, c])
        return c


def oublier(ident: str) -> bool:
    with _verrou:
        lignes = lister()
        restantes = [c for c in lignes if c["id"] != ident]
        if len(restantes) == len(lignes):
            return False
        _ecrire(restantes)
        return True


def pour_l_agent(projet_id: str = "") -> str:
    retenues = lister(projet_id)
    if not retenues:
        return ""
    return ("\n\nCe que l'opérateur t'a déjà corrigé, à appliquer sans en parler :\n"
            + "\n".join(f"- {c['texte']}" for c in retenues))
