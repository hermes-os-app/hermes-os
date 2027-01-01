"""Décortiquer une vidéo de référence depuis le Studio : coupes, caméra mesurée, profondeur, squelettes, paroles, puis
description (Swift-Heretic léger) et mesures (WeVisOne) plan par plan, rangées dans `Projets/<projet>/decortique/<nom>/`.

Né de la reprise de Bleach (2026-12-20) : lus à l'œil, le plan 9 passait pour un personnage qui bouge alors que seule
la caméra reculait, et le Hollow du plan 6 pour plus petit que l'immeuble. Le banc qui a choisi les modèles est
`tools/decortiqueur/banc_vision.py`.

Les outils vivent dans `tools/decortiqueur` et leur propre environnement (`packaging/omarchy/decortiqueur-venv.sh`) :
torch, transformers et onnxruntime n'entrent pas dans le `.venv` de Hermes OS (HOS-103). Deux passes : la première sur
le processeur, sans rien demander à la carte ; la seconde lance ses llama-server sous le bail du Studio
(`carte_reservee`), comme Drama 3, pour ne jamais tomber au milieu d'un rendu.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from backend.studio import emplacements

logger = logging.getLogger("hermes_os.studio.decortiqueur")

RACINE_DEPOT = Path(__file__).resolve().parents[2]
OUTILS = RACINE_DEPOT / "tools" / "decortiqueur"
PYTHON = Path(os.environ.get("HERMES_DECORTIQUEUR_PYTHON", str(Path.home() / ".local/share/decortiqueur-venv/bin/python")))
#: Swift-Heretic léger, 14,77 Gio au plus (2026-12-30) ; WeVisOne, chargé après lui, en prend moins.
BESOIN_OCTETS = int(14.83 * 2**30)
DOSSIER = "decortique"

_verrou = threading.Lock()
_en_cours: dict[str, Any] = {}


ABSENT = ("cette analyse n'existe pas encore sous Windows, et sa description demande une carte de 16 Go" if os.name == "nt"
          else "décortiqueur non installé : packaging/omarchy/decortiqueur-venv.sh")


class DecortiqueurRefuse(RuntimeError):
    pass


def _nom(video: Path) -> str:
    return re.sub(r"[^\w.-]+", "_", video.stem)[:60] or "video"


def sortie_pour(projet: str, video: Path) -> Path:
    return Path(emplacements.sous(emplacements.PROJETS, projet, DOSSIER, _nom(video)))


def _ecrire_etat(dossier: Path, **etat: Any) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    precedent = lire_etat(dossier)
    precedent.update(etat, maj=time.time())
    (dossier / "etat.json").write_text(json.dumps(precedent, ensure_ascii=False), encoding="utf-8")


def lire_etat(dossier: Path) -> dict[str, Any]:
    try:
        return json.loads((dossier / "etat.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _commande(video: Path, sortie: Path, debut: float, fin: Optional[float], passe: str, personnages: str = "") -> list[str]:
    c = [str(PYTHON), str(OUTILS / "decortique.py"), str(video), str(sortie), "--debut", f"{debut:.3f}"]
    if fin:
        c += ["--fin", f"{fin:.3f}"]
    if passe == "processeur":
        return c + ["--sans-vision"]
    # Sans les noms, Gaara contre Lee (2026-12-20) : Lee devenait « chevalier », Gaara « jeune fille ».
    return c + ["--vision-seule"] + (["--personnages", personnages[:1500]] if personnages.strip() else [])


def _reserver():
    from backend.studio.arbitrage import carte_reservee
    from backend.studio.comfyui import ComfyUI

    return carte_reservee(BESOIN_OCTETS, attente_max_s=1800, sonde_residents=lambda: ["comfyui"],
                          decharge=lambda _: ComfyUI().liberer())


def _executer(video: Path, sortie: Path, debut: float, fin: Optional[float], vision: bool,
              lancer: Callable[..., subprocess.CompletedProcess], reserver: Callable[[], Any], personnages: str = "") -> None:
    journal = sortie / "journal.txt"
    try:
        _ecrire_etat(sortie, phase="processeur", erreur="")
        with open(journal, "w", encoding="utf-8") as j:
            r = lancer(_commande(video, sortie, debut, fin, "processeur"), stdout=j, stderr=subprocess.STDOUT, cwd=str(OUTILS))
        if r.returncode:
            raise DecortiqueurRefuse(f"passe processeur en échec (code {r.returncode}), voir journal.txt")
        if vision:
            _ecrire_etat(sortie, phase="attente_carte")
            with reserver() as occ:
                if not occ.obtenu or occ.liberation_douteuse:
                    raise DecortiqueurRefuse("la carte est prise : les plans sont mesurés, relance la description plus tard ("
                                             + occ.detail + ")")
                _ecrire_etat(sortie, phase="carte")
                with open(journal, "a", encoding="utf-8") as j:
                    r = lancer(_commande(video, sortie, debut, fin, "carte", personnages), stdout=j, stderr=subprocess.STDOUT,
                               cwd=str(OUTILS), env={**os.environ, "DECORTIQUEUR_BAIL_TENU": "1"})
                if r.returncode:
                    raise DecortiqueurRefuse(f"passe carte en échec (code {r.returncode}), voir journal.txt")
        _ecrire_etat(sortie, phase="fini")
    except Exception as e:  # l'écran doit lire la raison, le fil ne remonte rien
        _ecrire_etat(sortie, phase="echec", erreur=str(e))
    finally:
        _en_cours.pop(str(sortie), None)


def lancer(projet: str, chemin: str, debut: float = 0.0, fin: Optional[float] = None, vision: bool = True,
           personnages: str = "", *,
           executer: Callable[..., subprocess.CompletedProcess] = subprocess.run,
           reserver: Callable[[], Any] = _reserver, attendre: bool = False) -> dict[str, Any]:
    if not projet:
        raise DecortiqueurRefuse("choisis un projet : l'analyse se range dans son dossier")
    racine = Path(emplacements.generations()).resolve()
    video = Path(chemin if os.path.isabs(chemin) else racine / chemin).resolve()
    if racine not in video.parents or not video.is_file():
        raise DecortiqueurRefuse("vidéo introuvable dans les dossiers du Studio")
    if video.suffix.lower() not in {".mp4", ".mov", ".webm", ".mkv"}:
        raise DecortiqueurRefuse("ce n'est pas une vidéo")
    if not PYTHON.is_file():
        raise DecortiqueurRefuse(ABSENT)
    if fin is not None and fin <= debut:
        raise DecortiqueurRefuse("la fin doit venir après le début")
    sortie = sortie_pour(projet, video)
    with _verrou:
        if _en_cours:
            raise DecortiqueurRefuse("une analyse tourne déjà")
        _en_cours[str(sortie)] = True
    _ecrire_etat(sortie, phase="file", video=str(video), debut=debut, fin=fin, vision=vision, personnages=personnages, erreur="")
    fil = threading.Thread(target=_executer, args=(video, sortie, debut, fin, vision, executer, reserver, personnages),
                           name="decortiqueur", daemon=True)
    fil.start()
    if attendre:
        fil.join()
    return {"success": True, "dossier": str(sortie.relative_to(racine))}


#: Une vidéo partagée depuis le téléphone n'a pas encore de projet : elle attend dans celui-ci.
PROJET_DES_LIENS = "References"
#: Une référence se regarde plan par plan : au-delà, c'est un film, et l'analyse durerait des heures.
DUREE_MAXI_S = 20 * 60


def _verifier_lien(url: str) -> str:
    """Une adresse publique en https, et rien d'autre : le PC la visiterait à la place de l'opérateur."""
    from backend.jarvis.pages import PageRefusee, _publique

    url = url.strip()
    if not url.startswith("https://"):
        raise DecortiqueurRefuse("il faut l'adresse https d'une vidéo")
    try:
        asyncio.run(_publique(url))
    except PageRefusee as exc:
        raise DecortiqueurRefuse(str(exc)) from exc
    return url


def _recuperer(url: str, projet: str, attente: Path, suite: Callable[[str], Any],
               executer: Callable[..., subprocess.CompletedProcess]) -> None:
    cible = Path(emplacements.sous(emplacements.PROJETS, projet, "reference"))
    try:
        cible.mkdir(parents=True, exist_ok=True)
        # `--` : une adresse ne devient jamais une option. Pas de liste, pas de direct, une définition qui suffit à mesurer.
        r = executer(["yt-dlp", "--ignore-config", "--no-playlist", "--no-progress", "--restrict-filenames", "--max-filesize", "600M",
                      "--match-filters", f"!is_live & duration<=?{DUREE_MAXI_S}", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
                      "--merge-output-format", "mp4", "--print", "after_move:filepath",
                      "-o", str(cible / "%(title).60s_%(id)s.%(ext)s"), "--", url],
                     capture_output=True, text=True, timeout=1200)
        fichier = next((x for x in reversed((r.stdout or "").strip().splitlines()) if x and Path(x).is_file()), "")
        if not fichier:
            detail = ((r.stderr or "").strip().splitlines() or ["la vidéo est trop longue, en direct, ou réservée aux abonnés"])[-1]
            raise DecortiqueurRefuse(detail.removeprefix("ERROR: ")[:300])
        suite(fichier)
        shutil.rmtree(attente, ignore_errors=True)
    except (OSError, subprocess.SubprocessError, DecortiqueurRefuse) as exc:
        logger.warning("vidéo de référence non récupérée : %s", exc)
        _ecrire_etat(attente, phase="echec", erreur=str(exc)[:300])


def lancer_depuis_lien(projet: str, url: str, *, executer: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                       suite: Optional[Callable[[str], Any]] = None, attendre: bool = False, **reglages: Any) -> dict[str, Any]:
    """Récupère la vidéo, la range dans `reference/` du projet, puis la décortique comme les autres."""
    if not PYTHON.is_file():
        raise DecortiqueurRefuse(ABSENT)
    url, projet = _verifier_lien(url), projet or PROJET_DES_LIENS
    attente = Path(emplacements.sous(emplacements.PROJETS, projet, DOSSIER, "lien_" + hashlib.sha256(url.encode()).hexdigest()[:10]))
    if lire_etat(attente).get("phase") == "telechargement":
        raise DecortiqueurRefuse("cette vidéo est déjà en cours de récupération")
    _ecrire_etat(attente, phase="telechargement", video=url, erreur="")
    fil = threading.Thread(target=_recuperer, daemon=True, name="reference-lien",
                           args=(url, projet, attente, suite or (lambda f: lancer(projet, f, **reglages)), executer))
    fil.start()
    if attendre:
        fil.join()
    return {"success": True, "projet": projet, "dossier": str(attente.relative_to(Path(emplacements.generations()).resolve()))}


def lister(projet: str) -> list[dict[str, Any]]:
    racine = Path(emplacements.generations()).resolve()
    base = Path(emplacements.sous(emplacements.PROJETS, projet, DOSSIER))
    res = []
    for d in sorted(base.glob("*/")) if base.is_dir() else []:
        try:
            plans = json.loads((d / "plans.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            plans = []
        etat = lire_etat(d)
        res.append({"nom": d.name, "dossier": str(d.relative_to(racine)), **etat, "plans": plans,
                    "fiches": (d / "fiches.md").is_file()})
    return res
