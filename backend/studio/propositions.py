"""Ce que l'écran de montage propose : caler sur la voix, retirer les temps morts, adoucir un raccord, couper sur la musique.

Chaque proposition est une mesure, jamais un goût : le niveau de la voix, le mouvement de l'image, la lumière de part et
d'autre d'une coupe, l'énergie de la musique. Rien n'est appliqué ici ; la route rend les nouvelles coupes, l'écran les
montre, et l'opérateur les prend ou non (2026-12-16).

Tout passe par ffmpeg et numpy, sur le processeur : un montage se prépare pendant qu'un rendu tient la carte.
"""
from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from typing import Any, Optional

import numpy as np

from backend.studio.montage import chronologie
from backend.studio.relecteur import duree_s, ffmpeg

#: Cadence et largeur de lecture pour mesurer le mouvement : assez pour voir un geste, 400 fois moins de pixels.
_IPS, _COTE = 12, 48
_ECH = 11025
#: Un silence qui sépare deux phrases, et le niveau sous lequel on n'entend plus parler (relatif à la voix elle-même).
_SILENCE_S, _SILENCE_DB = 0.22, -30.0
#: Ce qu'on laisse respirer après la dernière syllabe.
_AIR_S = 0.35
#: Écart de lumière moyenne (0 à 255) qui se voit comme un saut à la coupe.
SAUT_LUMIERE = 14.0
FONDU_S = 0.3
#: Un plan garde toujours au moins cela : plus court, l'œil n'a pas le temps de le lire.
PLAN_MINI_S = 1.2


def _brut(args: list[str]) -> bytes:
    ff = ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg introuvable")
    return subprocess.run([ff, "-v", "error", *args], capture_output=True, timeout=180).stdout


def _marque(chemin: str) -> float:
    return os.path.getmtime(chemin)


@lru_cache(maxsize=128)
def _images(chemin: str, _m: float) -> np.ndarray:
    """Le plan en petites images grises, 12 par seconde."""
    b = _brut(["-i", chemin, "-vf", f"fps={_IPS},scale={_COTE}:{_COTE}:flags=area,format=gray", "-f", "rawvideo", "-"])
    n = len(b) // (_COTE * _COTE)
    return np.frombuffer(b[:n * _COTE * _COTE], np.uint8).reshape(n, _COTE, _COTE).astype(np.float32)


@lru_cache(maxsize=32)
def _son(chemin: str, _m: float) -> np.ndarray:
    b = _brut(["-i", chemin, "-vn", "-ac", "1", "-ar", str(_ECH), "-f", "s16le", "-"])
    return np.frombuffer(b[:len(b) // 2 * 2], np.int16).astype(np.float32) / 32768


def silences(chemin: str) -> list[tuple[float, float]]:
    """Les silences d'une voix, en secondes ; le seuil suit son propre niveau, pas un chiffre fixe."""
    s = _son(chemin, _marque(chemin))
    pas = _ECH // 50
    if len(s) < pas * 5:
        return []
    rms = np.sqrt(np.mean(s[:len(s) // pas * pas].reshape(-1, pas) ** 2, axis=1) + 1e-10)
    muet = 20 * np.log10(rms / np.percentile(rms, 95)) < _SILENCE_DB
    bords = np.flatnonzero(np.diff(np.concatenate([[0], muet.astype(np.int8), [0]])))
    return [(a / 50, b / 50) for a, b in zip(bords[::2], bords[1::2]) if (b - a) / 50 >= _SILENCE_S]


def temps_forts(chemin: str) -> list[float]:
    """Les attaques nettes d'une musique : les hausses d'énergie par bandes qui dépassent franchement leur voisinage."""
    s = _son(chemin, _marque(chemin))
    n, pas = 1024, 256
    if len(s) < n * 8:
        return []
    trames = np.lib.stride_tricks.sliding_window_view(s, n)[::pas] * np.hanning(n).astype(np.float32)
    spectre = np.log1p(50 * np.abs(np.fft.rfft(trames, axis=1)))
    flux = np.concatenate([[0], np.maximum(0, np.diff(spectre, axis=0)).sum(axis=1)])
    large = int(0.8 * _ECH / pas)
    fond = np.convolve(flux, np.ones(large) / large, mode="same")
    proche = int(0.12 * _ECH / pas) or 1
    forts = []
    for i in range(proche, len(flux) - proche):
        if flux[i] == flux[i - proche:i + proche + 1].max() and flux[i] > 1.5 * fond[i] + 0.05 * flux.max():
            forts.append(round(i * pas / _ECH, 3))
    return forts


def bords_immobiles(chemin: str, debut: float, duree: float) -> tuple[float, float]:
    """Combien de secondes le plan reste figé à son début et à sa fin, dans la partie gardée.

    Le mouvement se compare à celui du plan lui-même : un plan calme du début à la fin n'a pas de temps mort, il est calme.
    """
    im = _images(chemin, _marque(chemin))[int(debut * _IPS):int(np.ceil((debut + duree) * _IPS))]
    if len(im) < _IPS:
        return 0.0, 0.0
    bouge = np.abs(np.diff(im, axis=0)).mean(axis=(1, 2))
    seuil = min(0.25 * float(np.percentile(bouge, 60)), 1.0)
    vivants = np.flatnonzero(bouge > max(seuil, 0.12))
    if not len(vivants):
        return 0.0, 0.0
    return round(vivants[0] / _IPS, 2), round((len(bouge) - 1 - vivants[-1]) / _IPS, 2)


def lumiere(chemin: str, instant: float) -> Optional[float]:
    im = _images(chemin, _marque(chemin))
    return float(im[min(len(im) - 1, max(0, int(instant * _IPS)))].mean()) if len(im) else None


def _coupe(gardes: list[tuple[float, float]]) -> list[dict[str, float]]:
    return [{"debut_s": round(d, 2), "fin_s": round(d + t, 2)} for d, t in gardes]


def _bouge(avant: list[tuple[float, float]], apres: list[tuple[float, float]]) -> bool:
    return any(abs(a[0] - b[0]) > 0.04 or abs(a[1] - b[1]) > 0.04 for a, b in zip(avant, apres))


def _deplacer_les_coupes(gardes: list[tuple[float, float]], entieres: list[float], joints: list[float],
                         cibles: list[float], portee: float) -> list[tuple[float, float]]:
    """Chaque fin de plan glisse vers la cible la plus proche, si le plan a de quoi s'allonger ou se raccourcir."""
    neufs, t = list(gardes), 0.0
    for i in range(len(neufs) - 1):
        debut, duree = neufs[i]
        fin = t + duree
        proches = sorted((c for c in cibles if abs(c - fin) <= portee), key=lambda c: abs(c - fin))
        for c in proches:
            voulue = c - t
            if PLAN_MINI_S <= voulue <= entieres[i] - debut + 1e-3:
                duree = voulue
                break
        neufs[i] = (debut, round(duree, 3))
        t += duree - joints[i]
    return neufs


def proposer(plans: list[str], *, coupes: Optional[list[Any]] = None, fondus: Optional[list[float]] = None,
             voix: str = "", repliques: Optional[list[dict[str, Any]]] = None, musique: str = "",
             noms: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Les propositions utiles pour ce montage-là. Une proposition qui ne changerait rien n'est pas rendue."""
    gardes, _, joints, total = chronologie(plans, coupes, fondus)
    entieres = [duree_s(p) for p in plans]
    noms = [(noms or [])[i] if i < len(noms or []) else f"plan {i + 1}" for i in range(len(plans))]
    sorties: list[dict[str, Any]] = []

    def ajouter(id_: str, titre: str, texte: str, neufs: Optional[list[tuple[float, float]]] = None,
                f: Optional[list[float]] = None) -> None:
        _, _, _, apres = chronologie(plans, [(d, d + t) for d, t in neufs or gardes], f if f is not None else joints)
        sorties.append({"id": id_, "titre": titre, "texte": texte, "coupes": _coupe(neufs or gardes),
                        "fondus": f if f is not None else joints, "duree_s": apres, "avant_s": total})

    # 1. La voix commande la longueur : sous chaque réplique, le plan finit avec elle ; sous une voix continue, les
    #    coupes tombent dans ses silences.
    posees = [r for r in repliques or [] if r.get("plan") and 0 < int(r["plan"]) <= len(plans)]
    if posees:
        neufs = list(gardes)
        for i, (debut, _) in enumerate(gardes):
            fins = [float(r.get("debut_s") or 0) + duree_s(str(r["chemin"])) for r in posees if int(r["plan"]) == i + 1]
            if fins:
                neufs[i] = (debut, round(min(entieres[i] - debut, max(PLAN_MINI_S, max(fins) + _AIR_S)), 3))
        if _bouge(gardes, neufs):
            ajouter("voix", "Caler les plans sur la voix", "Chaque plan finit avec sa phrase.", neufs)
    elif voix:
        milieux = [(a + b) / 2 for a, b in silences(voix)]
        neufs = _deplacer_les_coupes(gardes, entieres, joints, milieux, 1.5)
        if _bouge(gardes, neufs):
            ajouter("voix", "Caler les plans sur la voix", "Les coupes tombent dans les silences de la voix.", neufs)

    # 2. Les temps morts.
    neufs, dits = list(gardes), []
    for i, (debut, duree) in enumerate(gardes):
        tete, queue = bords_immobiles(plans[i], debut, duree)
        tete, queue = (x if x >= 0.5 else 0.0 for x in (tete, queue))
        reste = duree - tete - queue
        if (tete or queue) and reste >= PLAN_MINI_S:
            neufs[i] = (debut + tete, round(reste, 3))
            ou = " et ".join(x for x in (f"{tete:.1f} s au début" if tete else "", f"{queue:.1f} s à la fin" if queue else "") if x)
            dits.append(f"« {noms[i]} » reste immobile {ou}")
    if dits:
        ajouter("morts", "Retirer les temps morts", " ; ".join(dits[:3]).replace(".", ",") + ".", neufs)

    # 3. Un saut de lumière à la coupe.
    f, dits = list(joints), []
    for i in range(len(plans) - 1):
        if joints[i]:
            continue
        a = lumiere(plans[i], gardes[i][0] + gardes[i][1] - 1 / _IPS)
        b = lumiere(plans[i + 1], gardes[i + 1][0])
        if a is not None and b is not None and abs(a - b) >= SAUT_LUMIERE:
            f[i] = FONDU_S
            dits.append(f"la lumière {'baisse' if b < a else 'monte'} d'un coup entre « {noms[i]} » et « {noms[i + 1]} »")
    if dits:
        texte = " ; ".join(dits[:3])
        ajouter("raccord", "Adoucir un raccord" if len(dits) == 1 else f"Adoucir {len(dits)} raccords",
                f"{texte[0].upper()}{texte[1:]}. Un fondu de 0,3 s les enchaîne.", None, f)

    # 4. Les coupes sur les attaques de la musique.
    if musique:
        neufs = _deplacer_les_coupes(gardes, entieres, joints, temps_forts(musique), 0.6)
        if _bouge(gardes, neufs):
            ajouter("musique", "Couper sur la musique", "Les coupes se placent sur le temps fort le plus proche.", neufs)
    return sorties


__all__ = ["bords_immobiles", "lumiere", "proposer", "silences", "temps_forts"]
