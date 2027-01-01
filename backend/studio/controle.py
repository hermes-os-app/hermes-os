"""La planche de contrôle d'un plan et son verdict (porte 3 de montage-video §0 bis), portée au Studio le 2026-12-13.

Né des incohérences d'Orphée (2026-11-26) : un trône en double, un regard vers un trône placé dans le dos. Aucun
outil ne voit ces fautes ; la planche met douze images du plan côte à côte pour qu'un œil les voie, et le verdict
écrit empêche qu'un plan non relu entre au montage sans que l'écran le dise (porte 4). Méthode d'origine :
`chaine-labo/proto-chasseur/continuite.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
from typing import Any

from backend.studio import emplacements, rendus
from backend.studio.relecteur import ffmpeg, ffprobe

QUESTIONS = (
    "Intention : sans le son, le plan raconte-t-il exactement l'intention ?",
    "Présents et absents : les bons personnages, rien en trop (pied, lyre, trône en double) ?",
    "Décor : celui de la vue déclarée, aucun objet unique répété, lumière juste ?",
    "Regards : chacun regarde où la fiche le dit, personne ne fixe l'objectif sans le vouloir ?",
    "Gestes et accessoires : geste rendu une fois, bonne main, rien ne naît de nulle part ?",
    "Parole : seule la bouche du locuteur bouge, synchrone ?",
    "Vitesse : mouvements à vitesse réelle, pas de ralenti ?",
    "Défauts techniques : croix de tuiles, mains, visages, fin dégradée ?",
)
VERDICTS = ("ok", "reserve", "refaire")
IMAGES = 12
_VERROU = threading.Lock()


class ControleImpossible(RuntimeError):
    pass


def _dossier() -> str:
    return emplacements.travail("controle")


def _registre() -> str:
    return os.path.join(_dossier(), "verdicts.json")


def _cle(video: str) -> str:
    return os.path.realpath(video)


def _images(video: str) -> int:
    r = subprocess.run([ffprobe(), "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", video], capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


def planche(video: str) -> dict[str, Any]:
    """Douze images du plan, numérotées, réparties sur toute sa durée (la fin dégradée comprise)."""
    if not os.path.isfile(video):
        raise ControleImpossible("vidéo introuvable")
    n = _images(video)
    if n <= 0:
        raise ControleImpossible("nombre d'images illisible")
    pas = max(1, -(-n // IMAGES))
    os.makedirs(_dossier(), exist_ok=True)
    nom = hashlib.sha1(f"{_cle(video)}:{os.path.getmtime(video)}".encode()).hexdigest()[:12]
    sortie = os.path.join(_dossier(), f"{os.path.splitext(os.path.basename(video))[0][:60]}_{nom}.jpg")
    if not os.path.exists(sortie):
        r = subprocess.run(
            [*(["nice"] if os.name == "posix" else []), ffmpeg(), "-v", "error", "-y", "-i", video, "-vf",
             f"select='not(mod(n\\,{pas}))',scale=360:-2,drawtext=text='%{{n}}':x=8:y=8:fontsize=34:"
             "fontcolor=yellow:borderw=3:bordercolor=black,tile=6x2", "-frames:v", "1", "-q:v", "3", sortie],
            capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
        if r.returncode != 0 or not os.path.exists(sortie):
            raise ControleImpossible((r.stderr or "ffmpeg a échoué")[:300])
    return {"planche": sortie, "images": n, "pas": pas, "questions": list(QUESTIONS), **lire(video)}


def tous() -> dict[str, Any]:
    """Tous les verdicts écrits, par chemin de fichier."""
    try:
        with open(_registre(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _trouver(registre: dict[str, Any], video: str) -> dict[str, Any]:
    """Le verdict du fichier, sinon celui de sa version sonore ou muette : c'est le même plan, jugé une fois."""
    base, ext = os.path.splitext(_cle(video))
    jumelle = base.removesuffix("-audio") if base.endswith("-audio") else f"{base}-audio"
    return registre.get(base + ext) or registre.get(jumelle + ext) or {}


def _ecrire_registre(registre: dict[str, Any]) -> None:
    os.makedirs(_dossier(), exist_ok=True)
    tmp = _registre() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(registre, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _registre())


def suivre(correspondances: dict[str, str]) -> None:
    """Un rush déplacé ou renommé garde son verdict (2026-12-23) : il redevenait « non relu » à chaque rangement."""
    reels = {**correspondances, **{os.path.realpath(k): os.path.realpath(v) for k, v in correspondances.items()}}
    with _VERROU:
        avant = tous()
        apres = {rendus.remplacer(k, reels): rendus.remplacer(v, reels) for k, v in avant.items()}
        if apres != avant:
            _ecrire_registre(apres)


def lire(video: str) -> dict[str, Any]:
    """Le verdict écrit pour ce plan, ou `absent`."""
    v = _trouver(tous(), video)
    return {"verdict": v.get("verdict") or "absent", "note": v.get("note") or "", "intention": v.get("intention") or ""}


def ecrire(video: str, verdict: str, note: str = "", intention: str = "") -> dict[str, Any]:
    if verdict not in VERDICTS:
        raise ControleImpossible(f"verdict inconnu : {verdict!r}")
    if verdict != "ok" and not note.strip():
        raise ControleImpossible("une réserve ou un « refaire » dit ce qui ne va pas")
    from backend.studio.verdicts import type_de_plan

    recette = rendus.par_fichier().get(_cle(video)) or {}
    parametres = recette.get("parametres") or {}
    with _VERROU:
        registre = tous()
        registre[_cle(video)] = {
            "verdict": verdict, "note": note.strip()[:2000], "intention": intention.strip()[:1000], "quand": time.time(),
            # La recette est recopiée ici : elle fait du verdict une leçon (`verdicts.py`), et `rendus.jsonl` peut être purgé.
            "identifiant": recette.get("identifiant") or "", "workflow": recette.get("workflow") or "",
            "consigne": recette.get("consigne") or "", "parametres": parametres,
            "type": type_de_plan(str(recette.get("consigne") or ""), parametres) if recette else ""}
        _ecrire_registre(registre)
    return lire(video)


def sans_verdict_ok(videos: list[str]) -> list[str]:
    """Porte 4 : les plans d'un montage qui n'ont pas de verdict OK (une réserve passe, elle est écrite)."""
    registre = tous()
    return [v for v in videos if _trouver(registre, v).get("verdict") not in ("ok", "reserve")]
