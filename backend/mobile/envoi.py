"""Envoyer l'application au téléphone, sans câble ni magasin (2026-12-31).

Le QR de « Relier mon téléphone » mène à une page servie par ce PC sur le réseau de la maison : elle donne l'application, puis la relie.

Les autres portes refusent d'écouter ailleurs que sur la boucle locale (`porte.py`). Celle-ci le fait, et c'est pour cela qu'elle ne sait
rien faire d'autre : trois fichiers publics sous un chemin tiré au sort, un quart d'heure, sur la seule adresse privée du PC. Elle ne
connaît ni jeton, ni API. Le code d'appairage voyage dans le fragment de l'adresse, que le navigateur garde pour lui.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import secrets
import socket
import sys
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

RACINE = Path(__file__).resolve().parents[2] / "mobile"
DUREE_S = 900.0
#: Fixe, pour qu'une règle de pare-feu suffise une fois pour toutes.
PORT_DEFAUT = 8030
CLIENTS_MAX = 12
_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")

_serveur: Optional[asyncio.AbstractServer] = None
_fin: Optional[asyncio.Task] = None
_vu: dict[str, Any] = {}


def fichier() -> Optional[Path]:
    """L'application neutre, sans l'adresse d'aucun PC. Absente tant qu'elle n'est pas livrée avec Hermes OS."""
    f = RACINE / "hermes-os.apk"
    return f if f.is_file() else None


def _port() -> int:
    try:
        return int(os.environ.get("HERMES_ENVOI_PORT", PORT_DEFAUT))
    except ValueError:
        return PORT_DEFAUT


def adresse_locale() -> str:
    """L'adresse de ce PC sur le réseau de la maison. Vide si elle n'est pas privée : cette page ne sort jamais de chez soi."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # aucun paquet ne part : le système dit seulement par où il passerait
        ip = ipaddress.ip_address(s.getsockname()[0])
        if ip.is_private and not ip.is_loopback and ip not in _TAILSCALE:
            return str(ip)
    return ""


def pare_feu(ip: str) -> str:
    """La commande qui laisse passer le téléphone, si un pare-feu connu est allumé. Windows pose la question lui-même."""
    if sys.platform != "linux" or not ip:
        return ""
    reseau = ipaddress.ip_network(f"{ip}/24", strict=False)
    with contextlib.suppress(OSError):
        if "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text(encoding="utf-8"):
            return f"sudo ufw allow from {reseau} to any port {_port()} proto tcp"
    if Path("/run/firewalld").exists():
        return f"sudo firewall-cmd --add-port={_port()}/tcp"
    return ""


def etat() -> dict[str, Any]:
    ouvert = _serveur is not None
    return {"disponible": fichier() is not None, "ouvert": ouvert, **{k: _vu.get(k, 0) for k in ("pages", "envois", "recus")},
            "pare_feu": _vu.get("pare_feu", "") if ouvert else ""}


def _reponse(statut: str, type_: str, taille: int, extra: str = "") -> bytes:
    return (f"HTTP/1.1 {statut}\r\nContent-Type: {type_}\r\nContent-Length: {taille}\r\nConnection: close\r\nCache-Control: no-store\r\n"
            f"X-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n{extra}\r\n").encode()


async def _servir(chemin: str, places: asyncio.Semaphore, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        if places.locked():
            return
        async with places:
            tete = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 10)
            methode, cible, _ = tete.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            fixes = {f"{chemin}": (RACINE / "installer.html", "text/html; charset=utf-8",
                                   "Content-Security-Policy: default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                   "base-uri 'none'; form-action 'none'; frame-ancestors 'none'\r\n"),
                     f"{chemin}icone.png": (RACINE / "icone-192.png", "image/png", "")}
            apk = fichier()
            if methode not in ("GET", "HEAD"):
                w.write(_reponse("405 Method Not Allowed", "text/plain", 0))
            elif cible in fixes:
                f, type_, extra = fixes[cible]
                corps = f.read_bytes()
                w.write(_reponse("200 OK", type_, len(corps), extra) + (corps if methode == "GET" else b""))
                _vu["pages"] += cible == chemin
            elif cible == f"{chemin}hermes-os.apk" and apk is not None:
                w.write(_reponse("200 OK", "application/vnd.android.package-archive", apk.stat().st_size,
                                 'Content-Disposition: attachment; filename="hermes-os.apk"\r\n'))
                await w.drain()
                if methode == "GET":
                    _vu["envois"] += 1
                    with apk.open("rb") as f:
                        await asyncio.get_running_loop().sendfile(w.transport, f)
                    _vu["recus"] += 1
            else:
                w.write(_reponse("404 Not Found", "text/plain", 0))
            await w.drain()
    except Exception as exc:  # noqa: BLE001 — un téléphone parti en cours de route ne concerne que lui
        logger.debug("envoi interrompu : %r", exc)
    finally:
        w.close()


async def ouvrir() -> Optional[str]:
    """Ouvre la page un quart d'heure et rend son adresse. `None` : pas de réseau privé, ou port pris ; le QR relie alors sans installer."""
    global _serveur, _fin
    await fermer()
    ip = adresse_locale()
    if not ip or fichier() is None:
        return None
    chemin, places = f"/{secrets.token_urlsafe(9)}/", asyncio.Semaphore(CLIENTS_MAX)
    try:
        _serveur = await asyncio.start_server(lambda r, w: _servir(chemin, places, r, w), ip, _port())
    except OSError as exc:
        logger.warning("page d'installation non ouverte : %s", exc)
        return None
    _vu.update(pages=0, envois=0, recus=0, ouverte_a=time.time(), pare_feu=pare_feu(ip))

    async def expirer() -> None:
        global _serveur
        await asyncio.sleep(DUREE_S)
        if _serveur is not None:
            _serveur.close()
            _serveur = None

    _fin = asyncio.create_task(expirer(), name="envoi-application")
    return f"http://{ip}:{_serveur.sockets[0].getsockname()[1]}{chemin}"


async def fermer() -> None:
    global _serveur, _fin
    if _fin is not None:
        _fin.cancel()
    if _serveur is not None:
        _serveur.close()
    _serveur = _fin = None
