"""Publier un site livré derrière un tunnel Cloudflare éphémère (2026-10-07).

Fait jusqu'ici à la main pour l'essai du site vitrine : copie filtrée,
`http.server` sur 127.0.0.1, `cloudflared tunnel --url`. Le bouton du
Cockpit fait exactement cela, et rien de plus.

**Jamais le workspace lui-même.** Le tunnel sert une copie qui ne garde que
des fichiers de site — pages, styles, scripts, images, polices. Le
workspace d'une mission contient `.hermes/` (l'objectif complet, le journal
de l'agent), des notes de conception, parfois des secrets : servi tel quel,
tout cela était lisible par quiconque devinait l'URL. La copie est figée :
une modification ultérieure du workspace ne se publie qu'en republiant.

Le tunnel est un « quick tunnel » : URL aléatoire en `trycloudflare.com`,
sans compte ni configuration, qui meurt avec le processus. Il meurt aussi
avec le backend — systemd tue le groupe du service.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

EXTENSIONS_PUBLIEES = {
    ".html", ".htm", ".css", ".js", ".mjs", ".webmanifest",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm", ".mp3", ".ogg",
}
TAILLE_MAX_FICHIER = 25 * 1024 * 1024
DELAI_URL_S = 45.0
_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_RACINE_COPIES = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hermes-os" / "publication"


class PublicationImpossible(Exception):
    """Une raison que l'opérateur doit lire, pas une trace."""


@dataclass
class Publication:
    cle: str
    workspace: str
    copie: Path
    port: int
    url: str = ""
    fichiers: int = 0
    debut: float = field(default_factory=time.time)
    serveur: Optional[asyncio.subprocess.Process] = None
    tunnel: Optional[asyncio.subprocess.Process] = None

    def etat(self) -> dict:
        vivant = all(p is not None and p.returncode is None for p in (self.serveur, self.tunnel))
        return {"publiee": vivant, "url": self.url if vivant else "", "fichiers": self.fichiers,
                "depuis": self.debut, "workspace": self.workspace}


_publications: dict[str, Publication] = {}


def copier(racine: Path, destination: Path) -> int:
    """Ne copie que des fichiers de site, hors de tout dossier caché."""
    if not (racine / "index.html").is_file():
        raise PublicationImpossible("pas d'index.html à la racine du workspace : rien à publier")
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    copies = 0
    for source in sorted(racine.rglob("*")):
        relatif = source.relative_to(racine)
        if (source.is_symlink() or not source.is_file()
                or any(p.startswith(".") or p == "node_modules" for p in relatif.parts)
                or source.suffix.lower() not in EXTENSIONS_PUBLIEES
                or source.stat().st_size > TAILLE_MAX_FICHIER):
            continue
        cible = destination / relatif
        cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, cible)
        copies += 1
    return copies


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _attendre_url(tunnel: asyncio.subprocess.Process) -> str:
    assert tunnel.stderr is not None
    while True:
        ligne = await tunnel.stderr.readline()
        if not ligne:
            raise PublicationImpossible("cloudflared s'est arrêté avant de donner une URL")
        if trouve := _URL.search(ligne.decode(errors="replace")):
            return trouve.group(0)


async def _vider(flux: Optional[asyncio.StreamReader]) -> None:
    # cloudflared écrit sans cesse sur stderr : un tube jamais lu se remplit
    # et le bloque.
    while flux is not None and await flux.readline():
        pass


async def publier(cle: str, workspace: str) -> dict:
    await arreter(cle)
    if not shutil.which("cloudflared"):
        raise PublicationImpossible("cloudflared n'est pas installé sur cette machine")
    racine = Path(workspace).resolve()
    if not racine.is_dir():
        raise PublicationImpossible(f"workspace introuvable : {workspace}")
    copie = _RACINE_COPIES / re.sub(r"[^A-Za-z0-9_-]", "_", cle)
    pub = Publication(cle=cle, workspace=str(racine), copie=copie, port=_port_libre())
    pub.fichiers = copier(racine, copie)
    pub.serveur = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "http.server", str(pub.port), "--bind", "127.0.0.1",
        "--directory", str(copie),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    # Une liste littérale qui nomme le binaire : c'est la forme que
    # l'inventaire des sorties (`frontieres_donnees`) sait reconnaître.
    commande = ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{pub.port}"]
    pub.tunnel = await asyncio.create_subprocess_exec(
        *commande, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _publications[cle] = pub
    try:
        pub.url = await asyncio.wait_for(_attendre_url(pub.tunnel), DELAI_URL_S)
    except (asyncio.TimeoutError, PublicationImpossible) as erreur:
        await arreter(cle)
        raise PublicationImpossible(
            f"le tunnel n'a pas donné d'URL en {DELAI_URL_S:.0f} s" if isinstance(erreur, asyncio.TimeoutError)
            else str(erreur)) from erreur
    asyncio.get_running_loop().create_task(_vider(pub.tunnel.stderr))
    return pub.etat()


async def arreter(cle: str) -> dict:
    pub = _publications.pop(cle, None)
    if pub is None:
        return {"publiee": False, "url": ""}
    for proc in (pub.tunnel, pub.serveur):
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                proc.kill()
    shutil.rmtree(pub.copie, ignore_errors=True)
    return {"publiee": False, "url": ""}


def etat(cle: str) -> dict:
    pub = _publications.get(cle)
    return pub.etat() if pub is not None else {"publiee": False, "url": ""}


__all__ = ["PublicationImpossible", "arreter", "copier", "etat", "publier"]
