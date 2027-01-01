"""Un document que l'opérateur et l'agent tiennent à deux, à côté de la conversation (2026-12-24).

Un fichier Markdown par conversation, sous la racine d'état. Chacun écrit sur la version qu'il a lue : si l'autre est passé entre
temps, l'écriture est refusée et non fusionnée. Un paragraphe perdu en silence coûte plus cher qu'une relecture.
"""
from __future__ import annotations

import hashlib
import re
import threading
from typing import Any

TAILLE_MAX = 200_000
_verrou = threading.RLock()


class VersionPerimee(ValueError):
    pass


def _fichier(session_id: str):
    from backend.core import etat

    if not re.fullmatch(r"[\w-]{1,80}", session_id):
        raise ValueError("identifiant de conversation invalide")
    return etat.chemin("conversation", "documents", f"{session_id}.md")


def _version(contenu: str) -> str:
    return hashlib.sha256(contenu.encode()).hexdigest()[:12] if contenu else ""


def lire(session_id: str) -> dict[str, Any]:
    try:
        contenu = _fichier(session_id).read_text(encoding="utf-8")
    except FileNotFoundError:
        contenu = ""
    return {"session_id": session_id, "contenu": contenu, "version": _version(contenu)}


def ecrire(session_id: str, contenu: str, version: str) -> dict[str, Any]:
    if len(contenu) > TAILLE_MAX:
        raise ValueError(f"document trop long : {TAILLE_MAX} caractères au plus")
    with _verrou:
        if lire(session_id)["version"] != version:
            raise VersionPerimee("le document a changé depuis ta lecture : relis-le avant d'écrire")
        f = _fichier(session_id)
        provisoire = f.with_suffix(".tmp")
        provisoire.write_text(contenu, encoding="utf-8")
        provisoire.replace(f)
    return lire(session_id)
