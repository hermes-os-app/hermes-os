"""Dossiers surveillés : un document déposé est lu, rendu retrouvable par le chat, et rangé dans les papiers si c'est une facture.

Une lecture par minute, sans service de plus. Rien n'est déplacé, renommé ni effacé dans le dossier : Hermes le lit, c'est tout.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.quotidien import papiers
from backend.quotidien.semaine import SaisieRefusee

logger = logging.getLogger("hermes_os.quotidien.dossiers")
PERIODE_S = 60.0
#: Un fichier encore en cours de copie change : on attend qu'il se taise.
REPOS_S = 15.0
FICHIERS_MAX = 2000
OCTETS_MAX = 25_000_000
_verrou = threading.RLock()


def _fichier() -> Path:
    return etat.chemin("config", "dossiers-surveilles.json")


def _lire() -> dict[str, Any]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"dossiers": [], "vus": {}}
    except (OSError, ValueError):
        return {"dossiers": [], "vus": {}}


def _ecrire(d: dict[str, Any]) -> None:
    ecrire_texte(_fichier(), json.dumps(d, ensure_ascii=False))


def _lisibles() -> set[str]:
    from backend.documents.extractor import supported_suffixes

    # Des documents, pas du code : l'extracteur sait aussi lire les scripts, dont le graphe du dépôt s'occupe déjà.
    return (supported_suffixes() & {".docx", ".md", ".txt", ".csv", ".html"}) | papiers.ACCEPTES


def _parcourir(racine: str) -> list[tuple[str, float, int]]:
    """Trois niveaux, sans les dossiers cachés ni les liens, qui mèneraient hors du dossier choisi."""
    suffixes, trouves = _lisibles(), []
    for dossier, sous, noms in os.walk(racine):
        niveau = len(Path(dossier).relative_to(racine).parts)
        sous[:] = [] if niveau >= 2 else [s for s in sous if not s.startswith(".") and s != "node_modules"]
        for n in noms:
            p = os.path.join(dossier, n)
            if n.startswith(".") or os.path.splitext(n)[1].lower() not in suffixes or os.path.islink(p):
                continue
            try:
                s = os.stat(p)
            except OSError:
                continue
            trouves.append((p, s.st_mtime, s.st_size))
            if len(trouves) >= FICHIERS_MAX:
                return trouves
    return trouves


def vue() -> dict[str, Any]:
    d = _lire()
    sortie = []
    for x in d["dossiers"]:
        siens = {p: v for p, v in d["vus"].items() if v["dossier"] == x["id"]}
        rates = [{"nom": Path(p).name, "raison": v["erreur"]} for p, v in siens.items() if v.get("erreur")]
        sortie.append({**x, "present": os.path.isdir(x["chemin"]), "lus": sum(v.get("lu", False) for v in siens.values()), "rates": rates[-5:]})
    return {"dossiers": sortie}


def surveiller(chemin: str, *, factures: bool = True, deja_la: bool = False) -> dict[str, Any]:
    from backend.security.choix_outils import dossier_interdit

    p = Path(chemin.strip()).expanduser()
    if not chemin.strip() or not p.is_absolute() or not p.is_dir():
        raise SaisieRefusee("ce dossier n'existe pas")
    p = p.resolve()
    maison = Path.home().resolve()
    if p == maison or p in maison.parents:
        raise SaisieRefusee("choisis un dossier plus précis que tout ton ordinateur")
    if any(x.startswith(".") for x in p.parts) or p.is_relative_to(etat.racine()):
        raise SaisieRefusee("un dossier caché garde souvent des accès : Hermes ne le surveille pas")
    if dossier_interdit(p):
        raise SaisieRefusee("tu as interdit ce dossier à Hermes (Garde, Sécurité)")
    with _verrou:
        d = _lire()
        if any(x["chemin"] == str(p) for x in d["dossiers"]):
            raise SaisieRefusee("ce dossier est déjà surveillé")
        ident = uuid.uuid4().hex[:8]
        d["dossiers"].append({"id": ident, "chemin": str(p), "factures": bool(factures), "depuis": time.time()})
        if not deja_la:
            d["vus"].update({f: {"dossier": ident, "m": m, "t": t} for f, m, t in _parcourir(str(p))})
        _ecrire(d)
    return vue()


def cesser(ident: str) -> dict[str, Any]:
    """Ce qui a été lu reste retrouvable ; Hermes ne regarde plus ce dossier."""
    with _verrou:
        d = _lire()
        d["dossiers"] = [x for x in d["dossiers"] if x["id"] != ident]
        d["vus"] = {p: v for p, v in d["vus"].items() if v["dossier"] != ident}
        _ecrire(d)
    return vue()


def a_lire(maintenant: float) -> list[tuple[dict[str, Any], str, float, int]]:
    d = _lire()
    return [(x, p, m, t) for x in d["dossiers"] if os.path.isdir(x["chemin"]) for p, m, t in _parcourir(x["chemin"])
            if maintenant - m >= REPOS_S and (p not in d["vus"] or (d["vus"][p]["m"], d["vus"][p]["t"]) != (m, t))]


def _indexer(chemin: str, texte: str) -> None:
    from backend.core.agent_registry import get_agent_registry

    get_agent_registry().get("echo").index_document(chemin, texte, {"source": Path(chemin).name, "source_path": chemin, "format": "text"})


async def _traiter(x: dict[str, Any], chemin: str, taille: int) -> str:
    """La raison de l'échec, ou rien."""
    if taille > OCTETS_MAX:
        return "plus de 25 Mo"
    contenu = await asyncio.to_thread(Path(chemin).read_bytes)
    suffixe = Path(chemin).suffix.lower()
    if suffixe in papiers.ACCEPTES:
        texte = await papiers._texte_de(suffixe, contenu)
    else:
        from backend.documents.extractor import extract_text

        texte = (await asyncio.to_thread(extract_text, Path(chemin), data=contenu)).text
    if not texte.strip():
        return "aucun texte à lire"
    await asyncio.to_thread(_indexer, chemin, texte)
    trouve = papiers.comprendre(texte)
    # Un montant et une date limite : c'est à payer. Un seul des deux se trouve dans n'importe quel document.
    if x["factures"] and suffixe in papiers.ACCEPTES and trouve["montant"] and trouve["echeance"]:
        await asyncio.to_thread(papiers.ranger, Path(chemin).name, contenu, texte)
    return ""


async def passer() -> int:
    """Un tour de tous les dossiers. Un fichier raté n'est pas relu en boucle : il le sera s'il change."""
    faits = 0
    for x, p, m, t in await asyncio.to_thread(a_lire, time.time()):
        try:
            erreur = await _traiter(x, p, t)
        except Exception as exc:  # noqa: BLE001 — un fichier illisible n'arrête pas les suivants
            logger.warning("document surveillé illisible : %s", type(exc).__name__)
            erreur = f"lecture impossible ({type(exc).__name__})"
        with _verrou:
            d = _lire()
            if any(y["id"] == x["id"] for y in d["dossiers"]):
                d["vus"][p] = {"dossier": x["id"], "m": m, "t": t, **({"erreur": erreur} if erreur else {"lu": True})}
                _ecrire(d)
        faits += not erreur
    return faits


async def boucle() -> None:
    while True:
        try:
            if _lire()["dossiers"]:
                await passer()
        except Exception:  # noqa: BLE001
            logger.warning("dossiers surveillés non lus", exc_info=True)
        await asyncio.sleep(PERIODE_S)
