"""Trouver le son d'une action, dans l'ordre de montage-video §5, porté au Studio le 2026-12-13.

1. La banque locale (`Bibliotheque/sons`), classée **à l'écoute** par earshot, jamais d'après le nom du fichier.
2. Rien de juste : Openverse, CC0 et domaine public seulement (chaîne monétisée : ni NC, ni ND, ni SA), rangé dans la
   banque avec son crédit, puis classé de la même façon.
3. Toujours rien : `earshot make` fabrique le son (sur le processeur, rendu libre d'usage commercial).

L'oreille d'earshot se trompe aussi (« rain on a window » a classé un feu qui crépite en tête) : l'écran fait écouter
chaque candidat avant de le prendre.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from typing import Any, Optional

import httpx

from backend.studio import emplacements

API_OPENVERSE = "https://api.openverse.org/v1/audio/"
#: Licences gardées (montage-video §9) : CC0 et marque du domaine public.
LICENCES = "cc0,pdm"
DUREE_MAX_S = 30
EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg"}


class BruitageImpossible(RuntimeError):
    pass


def banque() -> str:
    return emplacements.sous("Bibliotheque", "sons")


def _earshot() -> str:
    binaire = shutil.which("earshot") or os.path.expanduser("~/.local/bin/earshot")
    if not os.path.isfile(binaire):
        raise BruitageImpossible("earshot n'est pas installé")
    return binaire


def _slug(texte: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "_", texte.lower()).strip("_")[:n] or "son"


def classer(description: str, chemins: list[str], top: int = 8) -> list[dict[str, Any]]:
    """Les sons classés par earshot selon la description (anglais) : z calibré et verdict (strong, plausible…)."""
    if not chemins:
        return []
    r = subprocess.run([_earshot(), "rank", description, *chemins, "--top", str(top), "--json"],
                       capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    try:
        return json.loads(r.stdout).get("results") or []
    except ValueError as e:
        raise BruitageImpossible(f"earshot rank illisible : {(r.stderr or r.stdout)[-300:]}") from e


def _filtrer(requete: str) -> str:
    """La requête telle qu'elle a le droit de partir chez Openverse : même autorité que `web_search._filtrer`.

    Ce qui sort est une description de bruitage écrite à l'écran ; un secret ou un chemin personnel n'y a rien à faire,
    et une requête caviardée ne part pas (ce ne serait plus la recherche demandée).
    """
    from backend.security import pare_feu

    decision = pare_feu.examiner([{"role": "user", "content": requete}])
    if not decision.envoyable or decision.messages[0].get("content") != requete:
        raise BruitageImpossible(f"pare-feu de données : requête refusée ({decision.resume()})")
    return requete


def _transport() -> Optional[httpx.BaseTransport]:
    """`None` en production ; les tests y branchent un `MockTransport`, aucun octet ne sort pendant la suite."""
    return None


def openverse(requete: str, categorie: str, n: int = 5) -> list[str]:
    """Chercher sur Openverse et ranger au plus `n` sons courts dans la banque, crédit compris."""
    requete = _filtrer(requete)
    dossier = os.path.join(banque(), "openverse", _slug(categorie, 30))
    os.makedirs(dossier, exist_ok=True)
    ranges: list[str] = []
    with httpx.Client(timeout=30.0, follow_redirects=True, transport=_transport(),
                      headers={"User-Agent": "HermesOS-studio-sons/1.0"}) as client:
        r = client.get(API_OPENVERSE, params={"q": requete, "license": LICENCES, "page_size": min(n * 3, 50)})
        r.raise_for_status()
        resultats = [x for x in r.json().get("results") or []
                     if x.get("license") in ("cc0", "pdm") and (x.get("duration") or 0) <= DUREE_MAX_S * 1000]
        with open(os.path.join(banque(), "openverse", "credits.jsonl"), "a", encoding="utf-8") as credits:
            for x in resultats[:n]:
                ext = "." + (x.get("filetype") or "mp3").lower()
                if ext not in EXTENSIONS:
                    continue
                chemin = os.path.join(dossier, f"{_slug(x.get('title') or x['id'], 50)}_{x['id'][:8]}{ext}")
                if not os.path.exists(chemin):
                    try:
                        f = client.get(x["url"])
                        f.raise_for_status()
                    except httpx.HTTPError:
                        continue
                    with open(chemin, "wb") as sortie:
                        sortie.write(f.content)
                    credits.write(json.dumps({"fichier": os.path.relpath(chemin, os.path.join(banque(), "openverse")),
                                              "titre": x.get("title"), "auteur": x.get("creator"),
                                              "licence": x.get("license"), "source": x.get("foreign_landing_url"),
                                              "quand": time.strftime("%Y-%m-%d")}, ensure_ascii=False) + "\n")
                    time.sleep(1)   # téléchargements polis, un à la fois
                ranges.append(chemin)
    return ranges


def fabriquer(description: str) -> str:
    """En dernier recours : earshot fabrique le son, rangé dans la banque sous `fabriques/`."""
    dossier = os.path.join(banque(), "fabriques")
    os.makedirs(dossier, exist_ok=True)
    sortie = os.path.join(dossier, f"{_slug(description)}_{time.strftime('%m%d_%H%M%S')}.wav")
    r = subprocess.run([_earshot(), "make", description, "-o", sortie], capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not os.path.isfile(sortie):
        raise BruitageImpossible(f"earshot make a échoué : {(r.stderr or r.stdout)[-300:]}")
    return sortie


def _sons(dossier: str) -> list[str]:
    return [os.path.join(d, f) for d, sous, fichiers in os.walk(dossier)
            for f in fichiers if os.path.splitext(f)[1].lower() in EXTENSIONS and not f.startswith(".")]


def _sans_oreille(description: str, categorie: str, en_ligne: bool, top: int) -> dict[str, Any]:
    """Sans earshot (Linux seulement), rien ne classe à l'écoute : les sons dont le nom convient, puis Openverse dans son ordre (2026-12-28)."""
    mots = [m for m in _slug(description, 80).split("_") if len(m) > 2]
    trouves = [(c, "banque") for c in _sons(banque()) if any(m in os.path.basename(c).lower() for m in mots)][:top]
    etapes = [f"banque : {len(trouves)} par leur nom"]
    if en_ligne:
        deja = {os.path.realpath(c) for c, _ in trouves}
        nouveaux = [c for c in openverse(description, categorie) if os.path.realpath(c) not in deja]
        etapes.append(f"Openverse : {len(nouveaux)} rangé(s) dans la banque")
        trouves += [(c, "openverse") for c in nouveaux]
    if not trouves:
        raise BruitageImpossible("aucun son trouvé : décris-le en anglais, avec des mots simples (door slam, rain, wings flapping)")
    return {"candidats": [{"path": c, "source": s, "verdict": "à écouter", "z": 0.0} for c, s in trouves[:top + 2]], "etapes": etapes}


def trouver(description: str, *, categorie: str = "divers", en_ligne: bool = True, fabriquer_si_rien: bool = True,
            toujours_en_ligne: bool = False, top: int = 6) -> dict[str, Any]:
    """Les meilleurs candidats pour la description (anglais), et le chemin suivi pour les trouver."""
    description = description.strip()
    if not description:
        raise BruitageImpossible("il faut décrire le son (en anglais : earshot écoute en anglais)")
    try:
        _earshot()
    except BruitageImpossible:
        return _sans_oreille(description, categorie, en_ligne or toujours_en_ligne, top)
    etapes = []
    candidats = [dict(c, source="banque") for c in classer(description, _sons(banque()), top)]
    etapes.append(f"banque : {len(candidats)} classé(s)")
    # `toujours_en_ligne` : l'oreille d'earshot classe parfois « strong » un son faux (des grillons pour « a hawk
    # screech », essai du 2026-12-13) ; l'opérateur qui l'entend peut demander Openverse quand même.
    if en_ligne and (toujours_en_ligne or not any(c.get("verdict") == "strong" for c in candidats)):
        nouveaux = openverse(description, categorie)
        etapes.append(f"Openverse : {len(nouveaux)} rangé(s) dans la banque")
        candidats += [dict(c, source="openverse") for c in classer(description, nouveaux, top)]
    if fabriquer_si_rien and not any(c.get("verdict") == "strong" for c in candidats):
        fait = fabriquer(description)
        etapes.append("fabriqué par earshot")
        candidats += [dict(c, source="earshot") for c in classer(description, [fait], 1)]
    uniques: dict[str, dict] = {}
    for c in sorted(candidats, key=lambda c: c.get("z") or 0, reverse=True):
        uniques.setdefault(os.path.realpath(c["path"]), c)
    return {"candidats": list(uniques.values())[:top + 2], "etapes": etapes}
