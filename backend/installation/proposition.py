"""Quels modèles proposer à cette personne : sa carte, sa mémoire, son disque, son pays et son usage.

Rien n'est téléchargé d'ici. Seul le petit modèle de base arrive de lui-même (`registre.LOTS["base"]`) ; le reste est une liste avec
une raison par ligne, que l'utilisateur coche. Les faits viennent de `registre` (ce qui tient) et de `config/licences.yaml` (ce qui
est permis) : ce module ne porte aucune limite à lui.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

from backend.installation import pays as p

PERSONNEL, PROFESSIONNEL = "personnel", "professionnel"
USAGES = (PERSONNEL, PROFESSIONNEL)
CONSEILLE, POSSIBLE, A_CONFIRMER, ECARTE = "conseille", "possible", "a_confirmer", "ecarte"
#: Gardés libres : un disque plein à ras bord arrête aussi bien Windows que la base de Hermes OS.
MARGE_DISQUE = 10_000_000_000
#: Utiles à la plupart des gens dès qu'ils tiennent. Les autres se choisissent.
D_OFFICE = frozenset({"principal", "embedding", "reranker", "ocr", "decide", "resume", "docker", "agent"})
#: Le nom de sa ligne dans `config/licences.yaml`, quand ce n'est pas un modèle du catalogue.
#: L'agent et son bac à sable ne sont pas des modèles, mais « Commencer léger » ne les pose pas sous Linux : ils n'étaient proposés nulle part sur
#: l'accueil, et le grand modèle choisi ensuite restait sans personne pour mener une mission (Ubuntu neuf, 2027-01-01).
AGENT = {"docker": "conditions" if sys.platform == "win32" else "oui", "agent": "oui"}
NOMS = {"decide": "GLiNER2.5-Decide", "ecoute": "Whisper small", "parole": "Pocket TTS", "studio": "Krea 2", "studio-video": "MiniMax H3",
        "studio-ltx": "LTX 2.5"}


def _licence(element: Any, tag: str, releves: list[dict]) -> dict:
    nom = NOMS.get(element.id, "")
    return next((r for r in releves if (tag and tag in (r.get("tags") or [])) or (nom and str(r.get("nom", "")).startswith(nom))), {})


def _releves() -> list[dict]:
    import yaml

    from installer.systeme import RACINE

    d = yaml.safe_load((RACINE / "config" / "licences.yaml").read_text(encoding="utf-8")) or {}
    return [r for groupe in d.values() if isinstance(groupe, list) for r in groupe if isinstance(r, dict)]


def _tags() -> dict[str, str]:
    from backend.installation import principal
    from installer.petits_modeles import PETITS

    return {"principal": principal.du_poste()[0], "base": principal.BASE, **{x.id: x.tag for x in PETITS}}


def _libre() -> Optional[int]:
    from installer.modeles import dossier_modeles

    dossier = Path(dossier_modeles())
    while not dossier.exists() and dossier != dossier.parent:
        dossier = dossier.parent
    try:
        return shutil.disk_usage(dossier).free
    except OSError:
        return None


def juger(element: Any, licence: dict, pays: str, usage: str) -> tuple[str, str]:
    """`(verdict, raison)`. Un refus de matériel passe avant une question de licence : il ne se discute pas."""
    if element.impossible:
        return ECARTE, element.impossible
    territoires = [str(t) for t in licence.get("territoires_exclus") or []]
    if territoires and not pays:
        return ECARTE, "sa licence exclut certains pays : indique le tien"
    if territoires and p.exclu(pays, territoires) and element.condition:
        # Son choix, en connaissance de cause (l'opérateur, 2026-12-27) : la limite est dite en entier, l'accord est daté.
        return A_CONFIRMER, "sa licence exclut ton pays, sauf accord écrit de l'éditeur"
    if territoires and p.exclu(pays, territoires):
        return ECARTE, "sa licence exclut ton pays, sauf accord écrit de l'éditeur"
    commercial = str(licence.get("commercial") or "à vérifier")
    if usage == PROFESSIONNEL and commercial == "non":
        return ECARTE, "sa licence interdit l'usage professionnel"
    if usage == PROFESSIONNEL and commercial != "oui":
        return POSSIBLE, "usage professionnel sous conditions : lis sa licence avant"
    if element.id in D_OFFICE:
        return CONSEILLE, "il tient sur ce PC"
    return POSSIBLE, "il tient sur ce PC, si tu en as l'usage"


def proposer(elements: Iterable[Any], reglage: dict[str, Any], *, releves: Optional[list[dict]] = None,
             tags: Optional[dict[str, str]] = None, libre: Optional[int] = None) -> dict[str, Any]:
    devine = "" if reglage.get("pays") else p.deviner()
    pays, usage = str(reglage.get("pays") or devine), str(reglage.get("usage") or PERSONNEL)
    releves, tags = _releves() if releves is None else releves, _tags() if tags is None else tags
    libre = _libre() if libre is None else libre
    reste = None if libre is None else libre - MARGE_DISQUE
    lignes = []
    for e in elements:
        if e.id == "base" or not (e.groupe == "modele" or e.id in NOMS or e.id in AGENT):
            continue
        licence = {"commercial": AGENT[e.id]} if e.id in AGENT else _licence(e, tags.get(e.id, ""), releves)
        verdict, raison = juger(e, licence, pays, usage)
        if verdict != ECARTE and not e.present() and reste is not None:
            if e.octets > reste:
                verdict, raison = ECARTE, f"il demande {e.octets / 1e9:.0f} Go de disque, il en reste {max(0, reste) / 1e9:.0f} d'utilisables"
            elif verdict == CONSEILLE:
                reste -= e.octets
        lignes.append({"id": e.id, "verdict": verdict, "raison": raison})
    return {"pays": pays, "pays_devine": bool(devine), "usage": usage, "libre": libre, "lignes": lignes}
