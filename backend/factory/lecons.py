"""I2/I3 (Factory v4) : les leçons apprises, rattachées à un rôle et à un type de mission (ou à un projet existant).

Une leçon est une consigne courte tirée d'un fait (retour de l'opérateur, réparation réussie, banc) et injectée au rôle
concerné, seulement pour le type de mission où elle a été apprise : un conseil de site web n'a rien à faire dans un
script, et une convention d'un dépôt existant ne vaut que pour lui.

Bornes (I3) : au plus `MAX_ACTIVES` leçons actives par rôle et par portée ; au-delà, la moins récemment utile est
archivée. Une leçon inutilisée depuis `INUTILISEE_JOURS`, ou jugée inutile au banc, est archivée. Rien n'est jamais
supprimé : une archive se relit et se réactive.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

MAX_ACTIVES = 8
INUTILISEE_JOURS = 30
_verrou = threading.Lock()


def fichier() -> Path:
    from backend.core import etat

    return etat.chemin("config", "factory_lecons.json")


def _lire(chemin: Optional[Path] = None) -> list[dict[str, Any]]:
    chemin = chemin or fichier()
    try:
        return list(json.loads(chemin.read_text(encoding="utf-8")).get("lecons") or [])
    except FileNotFoundError:
        return []


def _ecrire(lecons: list[dict[str, Any]], chemin: Optional[Path] = None) -> None:
    chemin = chemin or fichier()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps({"lecons": lecons}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(chemin)


def portee(recette: str, projet_id: str = "", depot_existant: bool = False) -> str:
    """Un dépôt existant a ses propres leçons ; un projet neuf partage celles de son type de mission."""
    return f"projet:{projet_id}" if depot_existant and projet_id else f"type:{recette}"


def _archiver(l: dict[str, Any], raison: str, maintenant: float) -> None:
    l.update(etat="archivee", archivee_le=maintenant, raison_archive=raison)


def _borner(lecons: list[dict[str, Any]], role: str, port: str, maintenant: float) -> None:
    actives = [l for l in lecons if l["etat"] == "active" and l["role"] == role and l["portee"] == port]
    actives.sort(key=lambda l: l.get("utilisee_le") or l["cree_le"], reverse=True)
    for l in actives[MAX_ACTIVES:]:
        _archiver(l, f"plus de {MAX_ACTIVES} leçons actives pour ce rôle et ce type", maintenant)


def ajouter(role: str, port: str, texte: str, source: str, *, chemin: Optional[Path] = None,
            maintenant: Optional[float] = None) -> dict[str, Any]:
    maintenant = time.time() if maintenant is None else maintenant
    texte = " ".join(texte.split())[:600]
    with _verrou:
        lecons = _lire(chemin)
        meme = next((l for l in lecons if l["role"] == role and l["portee"] == port and l["texte"] == texte), None)
        if meme:  # la même leçon réapprise se réactive au lieu de se dupliquer
            meme.update(etat="active", utilisee_le=maintenant)
            l = meme
        else:
            l = {"id": uuid.uuid4().hex[:12], "role": role, "portee": port, "texte": texte, "source": source,
                 "etat": "active", "cree_le": maintenant, "utilisee_le": None, "usages": 0}
            lecons.append(l)
        _borner(lecons, role, port, maintenant)
        _ecrire(lecons, chemin)
        return l


def actives(role: str, port: str, *, chemin: Optional[Path] = None, maintenant: Optional[float] = None,
            noter: bool = True) -> list[str]:
    """Les leçons à injecter au rôle ; leur usage est noté (ce qui les garde en vie)."""
    maintenant = time.time() if maintenant is None else maintenant
    with _verrou:
        lecons = _lire(chemin)
        choisies = [l for l in lecons if l["etat"] == "active" and l["role"] == role and l["portee"] == port]
        if noter and choisies:
            for l in choisies:
                l["utilisee_le"] = maintenant
                l["usages"] = int(l.get("usages") or 0) + 1
            _ecrire(lecons, chemin)
        return [l["texte"] for l in choisies[:MAX_ACTIVES]]


def entretenir(*, chemin: Optional[Path] = None, maintenant: Optional[float] = None) -> list[str]:
    """Archive les leçons inutilisées depuis `INUTILISEE_JOURS`. Rend leurs identifiants."""
    maintenant = time.time() if maintenant is None else maintenant
    limite = maintenant - INUTILISEE_JOURS * 86400
    with _verrou:
        lecons = _lire(chemin)
        archivees = []
        for l in lecons:
            if l["etat"] == "active" and (l.get("utilisee_le") or l["cree_le"]) < limite:
                _archiver(l, f"inutilisée depuis {INUTILISEE_JOURS} jours", maintenant)
                archivees.append(l["id"])
        if archivees:
            _ecrire(lecons, chemin)
        return archivees


def changer_etat(lid: str, etat: str, raison: str = "", *, chemin: Optional[Path] = None) -> dict[str, Any]:
    """`archivee` (à la main, ou inutile au banc) ou `active` (réactivation). Jamais de suppression."""
    if etat not in ("active", "archivee"):
        raise ValueError(f"état inconnu : {etat}")
    maintenant = time.time()
    with _verrou:
        lecons = _lire(chemin)
        l = next((x for x in lecons if x["id"] == lid), None)
        if l is None:
            raise KeyError(lid)
        if etat == "archivee":
            _archiver(l, raison or "archivée par l'opérateur", maintenant)
        else:
            l.update(etat="active", utilisee_le=maintenant)
            _borner(lecons, l["role"], l["portee"], maintenant)
        _ecrire(lecons, chemin)
        return l


def lister(*, chemin: Optional[Path] = None) -> list[dict[str, Any]]:
    return _lire(chemin)
