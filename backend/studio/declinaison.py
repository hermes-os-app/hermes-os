"""Décliner un film fini : une autre langue, un autre format, sans refaire un seul plan (2026-12-23, audit D8).

La version anglaise de Prométhée et son format téléphone ont été faits à la main : retraduire, renarrer, recadrer,
remonter. Les plans, eux, ne changent pas : les recadrer se fait au processeur, sans perte autre que les bords coupés.

- **Format** : chaque plan est recadré dans sa hauteur (ou sa largeur) entière, autour de ce qui y bouge et s'y détache ;
  l'opérateur déplace le cadre s'il se trompe. Les plans d'origine restent, les copies vont dans `montage/`.
- **Langue** : les répliques sont traduites par le réécrivain du Studio, relues par l'opérateur, puis dites par Drama 3
  (`narration.py`) quand il le demande. Une réplique dite à l'image par un personnage reste dans sa langue.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from functools import lru_cache
from typing import Any, Callable, Optional

import numpy as np

from backend.studio import emplacements
from backend.studio.relecteur import ffmpeg

FORMATS: dict[str, tuple[int, int]] = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1440, 1440)}
LANGUES = {"en": "English", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian", "pt": "Portuguese"}
#: La voix qui joue le même rôle dans l'autre langue : la chaîne anglaise est lue par `rupert`, les personnages par leur
#: double `-en` (dossiers de `Bibliotheque/voix/drama`).
_SOEURS = {("chaine", "en"): "rupert", ("rupert", "fr"): "chaine"}


class DeclinaisonImpossible(ValueError):
    pass


@lru_cache(maxsize=256)
def _profil(video: str, _marque: float) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Où se passe l'image : par colonne et par ligne, le détail et le mouvement, sur huit instants du plan."""
    from backend.studio.propositions import _brut

    l, h = 96, 96
    b = _brut(["-i", video, "-vf", f"fps=4,scale={l}:{h}:flags=area,format=gray", "-frames:v", "32", "-f", "rawvideo", "-"])
    n = len(b) // (l * h)
    if not n:
        raise DeclinaisonImpossible(f"plan illisible : {os.path.basename(video)}")
    im = np.frombuffer(b[:n * l * h], np.uint8).reshape(n, h, l).astype(np.float32)
    detail = np.abs(np.diff(im, axis=2, prepend=im[:, :, :1])).mean(axis=0) + np.abs(np.diff(im, axis=1, prepend=im[:, :1])).mean(axis=0)
    bouge = np.abs(np.diff(im, axis=0)).mean(axis=0) if n > 1 else np.zeros((h, l), np.float32)
    # Un visage est souvent dans la moitié haute, et le décor plein de détail sur les bords : le centre pèse un peu plus.
    poids = detail / (detail.mean() + 1e-3) + 1.5 * bouge / (bouge.mean() + 1e-3)
    centre = np.exp(-((np.arange(l) - l / 2) / (0.45 * l)) ** 2)
    poids = poids * centre[None, :]
    return tuple(poids.sum(axis=0).tolist()), tuple(poids.sum(axis=1).tolist())


def position(video: str, largeur: int, hauteur: int, format_: str) -> float:
    """La place du cadre proposée, de 0 (gauche ou haut) à 1 (droite ou bas) ; 0,5 quand il n'y a rien à couper."""
    vl, vh = FORMATS[format_]
    voulu, actuel = vl / vh, largeur / hauteur
    if abs(voulu - actuel) < 0.01:
        return 0.5
    colonnes, lignes = _profil(video, os.path.getmtime(video))
    serie, part = (colonnes, voulu / actuel) if voulu < actuel else (lignes, actuel / voulu)
    fenetre = max(1, int(round(part * len(serie))))
    sommes = np.convolve(np.array(serie), np.ones(fenetre), mode="valid")
    if len(sommes) < 2:
        return 0.5
    # Le milieu des meilleures places : au point le plus haut seul, un détail du décor ferait basculer le cadre.
    bonnes = np.flatnonzero(sommes >= sommes.max() * 0.985)
    return round(float(bonnes.mean()) / (len(sommes) - 1), 2)


def etudier(videos: list[str], format_: str) -> list[dict[str, Any]]:
    """Pour chaque plan : la place proposée du cadre, et la part d'image gardée."""
    from backend.studio.montage import _taille

    if format_ not in FORMATS:
        raise DeclinaisonImpossible(f"format inconnu : {format_}")
    vl, vh = FORMATS[format_]
    sortie = []
    for v in videos:
        taille = _taille(v)
        if not taille:
            raise DeclinaisonImpossible(f"plan illisible : {os.path.basename(v)}")
        l, h = taille
        gardee = min((vl / vh) / (l / h), (l / h) / (vl / vh))
        sortie.append({"chemin": v, "largeur": l, "hauteur": h, "position": position(v, l, h, format_), "garde": round(gardee, 3),
                       "sens": "horizontal" if vl / vh < l / h else "vertical"})
    return sortie


def recadrer(video: str, format_: str, place: float, dossier: str) -> str:
    """Le plan recadré, son compris, gardé sous un nom qui dit son format et sa place. Refait seulement s'il manque."""
    vl, vh = FORMATS[format_]
    place = min(1.0, max(0.0, float(place)))
    marque = hashlib.sha1(f"{os.path.realpath(video)}:{os.path.getmtime(video)}:{format_}:{place:.2f}".encode()).hexdigest()[:8]
    cible = os.path.join(dossier, f"{os.path.splitext(os.path.basename(video))[0]}_{format_.replace(':', 'x')}_{marque}.mp4")
    if os.path.isfile(cible):
        return cible
    os.makedirs(dossier, exist_ok=True)
    provisoire = cible + ".part.mp4"
    filtre = (f"crop='min(iw,ih*{vl}/{vh})':'min(ih,iw*{vh}/{vl})':'(iw-ow)*{place:.3f}':'(ih-oh)*{place:.3f}',"
              f"scale={vl}:{vh}:flags=lanczos,setsar=1")
    r = subprocess.run([*(["nice", "-n", "10"] if os.name == "posix" else []), ffmpeg() or "ffmpeg", "-v", "error", "-y", "-i", video,
                        "-map", "0:v:0", "-map", "0:a:0?", "-vf", filtre, "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", provisoire], capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not os.path.isfile(provisoire) or not os.path.getsize(provisoire):
        raise DeclinaisonImpossible(f"recadrage impossible : {(r.stderr or 'ffmpeg a échoué')[-200:]}")
    os.replace(provisoire, cible)
    return cible


def recadrer_tous(plans: list[dict[str, Any]], format_: str, projet: str) -> list[str]:
    if format_ not in FORMATS:
        raise DeclinaisonImpossible(f"format inconnu : {format_}")
    dossier = emplacements.sous(emplacements.dossier_rendu(projet, "montage"))
    return [recadrer(str(p["chemin"]), format_, float(p.get("position", 0.5)), dossier) for p in plans]


def voix_soeur(voix: str, langue: str, connues: list[dict[str, Any]]) -> str:
    """La voix à proposer pour cette langue ; `""` si le Studio n'en connaît pas : l'opérateur choisit alors."""
    ids = [str(v.get("id") or "") for v in connues]
    nom = voix.removeprefix("drama/")
    candidats = [_SOEURS.get((nom, langue), ""), f"{nom}-{langue}", nom.rsplit("-", 1)[0] if "-" in nom else ""]
    for c in candidats:
        if c and f"drama/{c}" in ids:
            return f"drama/{c}"
    return next((str(v["id"]) for v in connues if str(v.get("langue") or "").lower().startswith(langue)), "")


def traduire(lignes: list[str], langue: str, *, demander: Optional[Callable[..., str]] = None) -> dict[str, Any]:
    """Les répliques dans l'autre langue, une pour une. Une proposition : l'opérateur relit avant que la voix ne les dise."""
    from backend.studio import consigne, conversation

    if langue not in LANGUES:
        raise DeclinaisonImpossible(f"langue inconnue : {langue}")
    lignes = [l.strip() for l in lignes]
    if not any(lignes):
        raise DeclinaisonImpossible("aucune réplique à traduire")
    modele, num_ctx = consigne._modele()
    numerotees = "\n".join(f"{i}. {l}" for i, l in enumerate(lignes, 1))
    brut = (demander or consigne._demander)(modele, num_ctx, [
        {"role": "system", "content":
            f"Translate the voice-over lines of a short film into {LANGUES[langue]}. Each line must take about the same time to say as the "
            "original, because it is laid under a shot whose length is fixed. Keep names, keep the tone, one translation per line, "
            'same order. Answer with one JSON object only: {"lignes": ["...", "..."]}'},
        {"role": "user", "content": numerotees}], 180.0)
    d = conversation.extraire_json(brut) or {}
    rendues = d.get("lignes")
    if not isinstance(rendues, list) or len(rendues) != len(lignes):
        # Une ligne de trop ou de moins décalerait toutes les suivantes sous le mauvais plan.
        raise DeclinaisonImpossible(f"le modèle a rendu {len(rendues) if isinstance(rendues, list) else 0} lignes pour {len(lignes)} : réessaie")
    return {"lignes": [str(x).strip() for x in rendues], "modele": modele}


__all__ = ["DeclinaisonImpossible", "FORMATS", "LANGUES", "etudier", "position", "recadrer", "recadrer_tous", "traduire", "voix_soeur"]
