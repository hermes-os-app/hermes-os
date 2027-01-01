"""Regarder une vidéo et répondre à une question dessus (2026-12-27).

L'outil `video_analyze` de Hermes Agent envoie le fichier entier à un modèle qui lit la vidéo ; aucun modèle local d'ici ne le fait.
On montre donc au modèle de vision une planche d'images prises à intervalles réguliers, chacune marquée de son instant : il voit ce qui
change, pas ce qui bouge entre deux images, et la réponse le dit. Le son n'est pas écouté."""
from __future__ import annotations

import asyncio
import base64
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from backend.applications.service import ApplicationRefusee, _lisible

IMAGES = 12
COLONNES = 4
LARGEUR = 480
DUREE_MAX_S = 4 * 3600.0
QUESTION = "Que se passe-t-il dans cette vidéo, du début à la fin ?"
CONSIGNE = ("Cette planche montre {n} images d'une même vidéo de {duree} s, dans l'ordre : de gauche à droite, puis de haut en bas. L'instant de "
            "chacune, en secondes, est écrit en jaune en haut à gauche. Réponds en français à la question en citant les instants. Dis ce que tu "
            "vois, pas ce que tu supposes ; si la réponse ne se voit pas sur ces images, dis-le.\n\nQuestion : {question}")


def _duree(f: Path) -> float:
    from backend.studio.relecteur import ffprobe

    r = subprocess.run([ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "format=duration:stream=codec_type", "-of", "default=nw=1", str(f)],
                       capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    valeurs = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
    if valeurs.get("codec_type") != "video":
        raise ApplicationRefusee("ce fichier n'est pas une vidéo lisible")
    try:
        return float(valeurs["duration"])
    except (KeyError, ValueError):
        raise ApplicationRefusee("durée de la vidéo illisible") from None


def planche(f: Path, duree: float) -> bytes:
    """Une image au milieu de chaque douzième de la vidéo. Chacune se cherche seule : lire quatre heures en entier prendrait des minutes."""
    from backend.studio.relecteur import ffmpeg

    with tempfile.TemporaryDirectory(prefix="hermes-regard-") as d:
        def prendre(i: int) -> None:
            t = duree * (i + 0.5) / IMAGES
            subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(f), "-frames:v", "1", "-vf",
                            f"scale={LARGEUR}:{LARGEUR}:force_original_aspect_ratio=decrease,pad={LARGEUR}:{LARGEUR}:(ow-iw)/2:0,"
                            f"drawtext=text='{t:.1f} s':x=10:y=10:fontsize=30:fontcolor=yellow:borderw=3:bordercolor=black",
                            f"{d}/{i:02d}.png"], capture_output=True, timeout=60)
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(4) as bassin:
            list(bassin.map(prendre, range(IMAGES)))
        prises = sorted(Path(d).glob("*.png"))
        if not prises:
            raise ApplicationRefusee("aucune image n'a pu être lue dans cette vidéo")
        # Renumérotées : une image manquante arrêterait la planche à cet endroit.
        for i, p in enumerate(prises):
            p.rename(Path(d) / f"v{i:02d}.png")
        sortie = Path(d) / "planche.jpg"
        r = subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", f"{d}/v%02d.png", "-vf", f"tile={COLONNES}x{-(-len(prises) // COLONNES)}", "-frames:v", "1",
                            "-q:v", "3", str(sortie)], capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        if r.returncode or not sortie.is_file():
            raise ApplicationRefusee(f"planche impossible : {r.stderr[:200]}")
        return sortie.read_bytes()


async def regarder(fichier: str, question: str = "") -> dict[str, Any]:
    from backend.core.agent_registry import get_agent_registry
    from backend.mcp_server.server import _hors_du_tour

    f = await asyncio.to_thread(_lisible, fichier)
    duree = await asyncio.to_thread(_duree, f)
    if not 0 < duree <= DUREE_MAX_S:
        raise ApplicationRefusee("vidéo vide ou de plus de quatre heures")
    image = base64.b64encode(await asyncio.to_thread(planche, f, duree)).decode()
    consigne = CONSIGNE.format(n=IMAGES, duree=f"{duree:.1f}".replace(".", ","), question=" ".join(str(question or QUESTION).split())[:600])

    async def lire() -> dict[str, Any]:
        decision, flux = await get_agent_registry().get("hermes_eyes").analyze([image], prompt=consigne, context=f"Vidéo : {f.name}")
        return {"reponse": "".join([m async for m in flux]).strip(), "modele": decision.model}

    r = await _hors_du_tour(lire)
    if not r["reponse"]:
        raise ApplicationRefusee("le modèle de vision n'a rien répondu")
    return {**r, "fichier": f.name, "duree_s": round(duree, 1), "images_vues": IMAGES, "limite": "images fixes seulement : ni le son, ni ce qui se passe entre deux images"}
