"""Les vignettes des rendus, prêtes avant qu'on les regarde (2026-12-23, audit C5).

Elles se fabriquaient au premier affichage : ouvrir Prométhée après une nuit de rendus demandait jusqu'à 6 s d'images
vides, puis 3 ms les fois suivantes. Un rendu fini prépare maintenant la sienne, et l'écran fait préparer celles d'un
projet entier d'une traite. Une seule fabrication à la fois, en priorité basse : ffmpeg partage le processeur avec la voix.
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import threading
from typing import Iterable, Optional

from backend.studio import emplacements
from backend.studio.relecteur import ffmpeg

logger = logging.getLogger("hermes_os.studio.vignettes")

COTE = 360
_AVEC_IMAGE = {".mp4", ".webm", ".mov", ".mkv", ".png", ".jpg", ".jpeg", ".webp"}
_FOND = threading.Lock()


class VignetteImpossible(RuntimeError):
    pass


def chemin_de(source: str) -> str:
    """Où vit la vignette de ce fichier, dans cet état : un fichier réécrit en reçoit une neuve."""
    marque = hashlib.sha1(f"{source}:{os.path.getmtime(source)}".encode()).hexdigest()
    return emplacements.travail("vignettes", f"{marque}.jpg")


def fabriquer(source: str, *, doucement: bool = False) -> str:
    """La vignette de `source`, fabriquée si elle manque. Rend son chemin."""
    cible = chemin_de(source)
    if os.path.isfile(cible):
        return cible
    ff = ffmpeg()
    if not ff:
        raise VignetteImpossible("ffmpeg introuvable")
    os.makedirs(os.path.dirname(cible), exist_ok=True)
    provisoire = f"{cible}.{threading.get_ident()}.jpg"
    subprocess.run([*(["nice", "-n", "19"] if doucement and os.name == "posix" else []), ff, "-v", "error", "-i", source, "-vf",
                    f"scale={COTE}:{COTE}:force_original_aspect_ratio=decrease", "-frames:v", "1", "-q:v", "5", "-y", provisoire],
                   capture_output=True, timeout=60)
    if not os.path.isfile(provisoire) or not os.path.getsize(provisoire):
        raise VignetteImpossible("vignette impossible")
    os.replace(provisoire, cible)
    return cible


def preparer(fichiers: Iterable[str]) -> int:
    """Fabrique celles qui manquent, l'une après l'autre. N'échoue jamais ; rend le nombre de vignettes neuves."""
    neuves = 0
    with _FOND:
        for f in dict.fromkeys(fichiers):
            try:
                if os.path.splitext(f)[1].lower() in _AVEC_IMAGE and os.path.isfile(f) and not os.path.isfile(chemin_de(f)):
                    fabriquer(f, doucement=True)
                    neuves += 1
            except (OSError, VignetteImpossible, subprocess.SubprocessError):
                logger.warning("vignette non préparée : %s", f, exc_info=True)
    return neuves


def du_projet(projet: Optional[str]) -> list[str]:
    """Les fichiers que l'écran montrera à l'ouverture de ce projet, les plus visibles d'abord."""
    from backend.studio import tableau

    t = tableau.lire(projet or "")
    blocs = [*t["blocs"], *t["bibliotheque"]]
    return [f for f in dict.fromkeys([*(b.get("choisi") or "" for b in blocs), *(f for b in blocs for f in b["fichiers"])]) if f]


__all__ = ["VignetteImpossible", "chemin_de", "du_projet", "fabriquer", "preparer"]
