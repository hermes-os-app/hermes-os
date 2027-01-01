"""Tâches longues de la voix (installation, création) : un statut qui survit.

Pas un système de tâches générique : trois champs utiles, un fichier par
tâche, écrit atomiquement. Une tâche `en_cours` dont aucun fil de ce
processus ne répond se relit `interrompu` — après un redémarrage, le
Voice Center ne doit pas afficher « en cours » pour un travail mort.
"""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.voice.profils import maintenant

_vivantes: dict[str, threading.Thread] = {}
_verrou = threading.Lock()


def _dossier() -> Path:
    d = etat.resoudre_racine() / "voix" / "taches"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ecrire(t: dict[str, Any]) -> None:
    t["modifie_le"] = maintenant()
    ecrire_texte(_dossier() / f"{t['id']}.json", json.dumps(t, ensure_ascii=False, indent=2))


def lire(tache_id: str) -> dict[str, Any] | None:
    if not tache_id.isalnum() or len(tache_id) != 32:
        return None
    try:
        t = json.loads((_dossier() / f"{tache_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    with _verrou:
        vivante = tache_id in _vivantes and _vivantes[tache_id].is_alive()
    if t.get("statut") == "en_cours" and not vivante:
        t["statut"] = "interrompu"
    return t


def lancer(genre: str, travail: Callable[[], dict[str, Any] | None], **meta: Any) -> dict[str, Any]:
    """Lancer `travail` dans un fil ; son retour devient `resultat`, une
    exception devient `erreur` (jamais avalée, jamais un succès)."""
    t = {"id": uuid.uuid4().hex, "genre": genre, "statut": "en_cours",
         "debut": maintenant(), "resultat": None, "erreur": None, **meta}
    _ecrire(t)

    def _corps() -> None:
        try:
            t["resultat"] = travail()
            t["statut"] = "termine"
        except BaseException as e:  # noqa: BLE001
            t["statut"], t["erreur"] = "erreur", f"{type(e).__name__}: {e}"
        t["fin"] = maintenant()
        _ecrire(t)

    fil = threading.Thread(target=_corps, name=f"voix-{genre}", daemon=True)
    with _verrou:
        _vivantes[t["id"]] = fil
    fil.start()
    return t
