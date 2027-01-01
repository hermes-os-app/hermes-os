"""La porte distante de Hermes Mobile (§9.3b Lot A).

## Pourquoi une seconde porte

`tailscale serve` pointé sur le port du backend aurait mis **toute** l'API
sur le tailnet, jeton d'API compris : un jeton qui fuit, et le téléphone de
n'importe quel membre du tailnet ouvre la machine entière. Et le relais
d'inférence de l'agent (`/api/v1/relais-agent/`), qui se garde par « boucle
locale seulement », verrait toutes les requêtes Tailscale arriver… de la
boucle locale, puisque `tailscale serve` est un mandataire local.

La porte est un second écouteur, dans le même processus, sur
`127.0.0.1:8020` par défaut. C'est lui, et lui seul, que Tailscale sert.
Elle :

* sert le client (`/mobile/`), fichiers statiques sans secret ;
* laisse passer `/api/v1/mobile/pair` et `/auth`, qui se gardent seules ;
* exige pour **tout le reste** un jeton d'appareil (`hmd_`), en en-tête ou
  en sous-protocole WebSocket — le jeton d'API y est refusé, même valide ;
* transmet à l'application, où `GardeJeton` juge le jeton sur sa matrice.

Elle n'expose ni llama-server, ni Ollama, ni MCP (`/mcp` n'est pas dans la
matrice), ni le relais de l'agent.

## Où elle peut écouter

Boucle locale, ou une adresse Tailscale (100.64.0.0/10, fd7a:115c:a1e0::/48).
Toute autre adresse est refusée au démarrage : une porte sur `0.0.0.0`
serait sur le Wi-Fi du café.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
from pathlib import Path
from typing import Optional

from backend.mobile.garde import CHEMINS_PUBLICS, jeton_sous_protocole

logger = logging.getLogger(__name__)

RACINE_CLIENT = Path(__file__).resolve().parents[2] / "mobile"
HOTE_DEFAUT = "127.0.0.1"
PORT_DEFAUT = 8020

_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")

_TYPES = {".apk": "application/vnd.android.package-archive", ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".json": "application/json",
          ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
          ".png": "image/png", ".webp": "image/webp"}

#: Le client n'a besoin de rien d'autre que lui-même : pas de script tiers,
#: pas de connexion ailleurs qu'à la porte. `blob:` pour relire le WAV de
#: la synthèse vocale.
_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def _csp() -> str:
    """Un seul cadre possible : le mode complet, sur le port de sa porte. Il s'ouvre dans la page, sans barres de navigateur."""
    from backend.mobile.porte_complete import url_publique

    cockpit = url_publique()
    return _CSP + (f"; frame-src {cockpit}" if cockpit else "")


def hote_autorise(hote: str) -> bool:
    if hote in ("localhost",):
        return True
    try:
        ip = ipaddress.ip_address(hote)
    except ValueError:
        return False
    return ip.is_loopback or ip in _TAILSCALE_V4 or ip in _TAILSCALE_V6


def _entetes(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers") or []}


async def _repondre(send, statut: int, corps: bytes, type_: str,
                    extra: Optional[list[tuple[bytes, bytes]]] = None) -> None:
    entetes = [(b"content-type", type_.encode()), (b"content-length", str(len(corps)).encode()),
               (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer")]
    await send({"type": "http.response.start", "status": statut,
                "headers": entetes + (extra or [])})
    await send({"type": "http.response.body", "body": corps})


async def _json(send, statut: int, detail: str) -> None:
    await _repondre(send, statut, json.dumps({"detail": detail}).encode(), "application/json")


#: Au-delà, un fichier part par morceaux : l'application (137 Mo) tenait entière en mémoire à chaque mise à jour.
SEUIL_MORCEAUX = 1 << 20
MORCEAU = 256 * 1024


def _debut_demande(entetes, taille: int) -> int:
    """`Range: bytes=N-`, la seule forme que demande l'application pour reprendre un téléchargement coupé."""
    brut = next((v.decode("latin-1") for k, v in entetes if k.lower() == b"range"), "")
    n = brut.removeprefix("bytes=").removesuffix("-")
    return int(n) if brut.startswith("bytes=") and brut.endswith("-") and n.isascii() and n.isdigit() and int(n) < taille else 0


async def _par_morceaux(send, cible: Path, debut: int, type_: str, extra: list[tuple[bytes, bytes]]) -> None:
    with cible.open("rb") as f:
        taille = os.fstat(f.fileno()).st_size
        f.seek(debut)
        entetes = [(b"content-type", type_.encode()), (b"content-length", str(taille - debut).encode()),
                   (b"accept-ranges", b"bytes"), (b"x-content-type-options", b"nosniff"),
                   (b"referrer-policy", b"no-referrer"), *extra]
        if debut:
            entetes.append((b"content-range", f"bytes {debut}-{taille - 1}/{taille}".encode()))
        await send({"type": "http.response.start", "status": 206 if debut else 200, "headers": entetes})
        reste = taille - debut
        try:
            while reste:
                bloc = await asyncio.to_thread(f.read, min(MORCEAU, reste))
                if not bloc:
                    break
                reste -= len(bloc)
                await send({"type": "http.response.body", "body": bloc, "more_body": reste > 0})
        finally:
            # Une mise à jour ratée au téléphone ne laissait aucune trace ici (2026-12-31).
            logger.info("%s : envoyé de %d à %d sur %d", cible.name, debut, taille - reste, taille)


class PorteMobile:
    def __init__(self, app, *, racine_client: Path = RACINE_CLIENT):
        self.app = app
        self._racine = racine_client.resolve()

    async def __call__(self, scope, receive, send):
        genre = scope["type"]
        if genre == "lifespan":
            # L'application a déjà son cycle de vie, porté par l'écouteur
            # principal : le rejouer ici démarrerait tout une seconde fois.
            message = await receive()
            while message["type"] != "lifespan.shutdown":
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                message = await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        chemin = scope.get("path", "")
        entetes = _entetes(scope)
        if genre == "http":
            if chemin in ("", "/"):
                return await _repondre(send, 307, b"", "text/plain",
                                       [(b"location", b"/mobile/")])
            if chemin == "/mobile" or chemin.startswith("/mobile/"):
                return await self._statique(scope, send, chemin)
            if chemin in CHEMINS_PUBLICS and scope.get("method") == "POST":
                return await self.app(scope, receive, send)
        from backend.security.jeton_api import jeton_presente

        presente = jeton_presente(entetes) or (
            jeton_sous_protocole(entetes) if genre == "websocket" else "")
        if not presente.startswith("hmd_"):
            # Le jeton d'API n'ouvre rien ici, même valide : il ne doit
            # jamais avoir de raison de quitter la machine.
            if genre == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            return await _json(send, 401, "jeton d'appareil requis")
        # Ce qui atteint la porte vient du tailnet, par définition : on le
        # marque, pour que rien en aval ne le prenne pour la boucle locale.
        scope = {**scope, "client": ("tailscale", 0)}
        return await self.app(scope, receive, send)

    async def _statique(self, scope, send, chemin: str) -> None:
        if scope.get("method") not in ("GET", "HEAD"):
            return await _json(send, 405, "méthode non permise")
        relatif = chemin[len("/mobile"):].lstrip("/") or "index.html"
        cible = (self._racine / relatif).resolve()
        # Pas de sortie du dossier du client (`/mobile/../backend/...`).
        if self._racine not in cible.parents and cible != self._racine:
            return await _json(send, 404, "introuvable")
        if cible.is_dir():
            cible = cible / "index.html"
        if not cible.is_file():
            return await _json(send, 404, "introuvable")
        type_ = _TYPES.get(cible.suffix, "application/octet-stream")
        extra = [(b"content-security-policy", _csp().encode()),
                 # Le client change avec le dépôt : jamais servi d'un cache
                 # périmé. Le service worker garde une copie hors ligne.
                 (b"cache-control", b"no-cache")]
        if cible.name == "sw.js":
            extra.append((b"service-worker-allowed", b"/mobile/"))
        taille = cible.stat().st_size
        if taille > SEUIL_MORCEAUX and scope.get("method") == "GET":
            return await _par_morceaux(send, cible, _debut_demande(scope.get("headers") or [], taille), type_, extra)
        corps = cible.read_bytes()
        if scope.get("method") == "HEAD":
            corps = b""
        await _repondre(send, 200, corps, type_, extra)


# ── L'écouteur ─────────────────────────────────────────────────────────

class _ServeurSansSignaux:
    """`uvicorn.Server` sans capture des signaux : l'écouteur principal les
    tient déjà, et un second qui les capturerait les lui volerait — Ctrl-C
    n'arrêterait plus que la porte."""

    def __new__(cls, config):
        import uvicorn

        class Serveur(uvicorn.Server):
            def capture_signals(self):  # noqa: D401
                return contextlib.nullcontext()

        return Serveur(config)


_serveur = None
_tache: Optional[asyncio.Task] = None


def configuration() -> tuple[str, int]:
    hote = os.environ.get("HERMES_MOBILE_HOST", HOTE_DEFAUT).strip() or HOTE_DEFAUT
    brut = os.environ.get("HERMES_MOBILE_PORT", str(PORT_DEFAUT)).strip()
    try:
        port = int(brut)
    except ValueError:
        port = PORT_DEFAUT
    return hote, port


async def demarrer(app) -> Optional[str]:
    """Lance la porte ; rend son adresse, ou `None` si elle ne démarre pas.
    `HERMES_MOBILE_PORT=0` la désactive."""
    global _serveur, _tache
    import uvicorn

    hote, port = configuration()
    if port == 0:
        logger.info("porte mobile désactivée (HERMES_MOBILE_PORT=0)")
        return None
    if not hote_autorise(hote):
        logger.error("porte mobile NON démarrée : %s n'est ni la boucle locale ni une "
                     "adresse Tailscale", hote)
        return None
    config = uvicorn.Config(PorteMobile(app), host=hote, port=port, lifespan="off",
                            log_level="warning", access_log=False,
                            proxy_headers=False, ws="auto")
    _serveur = _ServeurSansSignaux(config)
    _tache = asyncio.create_task(_serveur.serve(), name="porte-mobile")
    # Laisser à uvicorn le temps de lier le port, pour dire vrai au journal.
    for _ in range(50):
        if _serveur.started or _tache.done():
            break
        await asyncio.sleep(0.02)
    if not _serveur.started:
        logger.error("porte mobile : écoute impossible sur %s:%s", hote, port)
        return None
    logger.info("porte mobile à l'écoute sur http://%s:%s (Tailscale : tailscale serve)",
                hote, port)
    return f"http://{hote}:{port}"


async def arreter() -> None:
    global _serveur, _tache
    if _serveur is not None:
        _serveur.should_exit = True
    if _tache is not None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(_tache, timeout=5)
    _serveur = _tache = None
