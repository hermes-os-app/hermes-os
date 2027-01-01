"""La porte complète : le Cockpit entier, sur le téléphone, sans interface retravaillée (§9.3b).

## Pourquoi une troisième porte

La porte mobile (`porte.py`, 8020) n'ouvre qu'une liste blanche de routes (`matrice.py`). Le Cockpit, lui, est servi par
Next, dont le middleware **ajoute lui-même le jeton d'API** à chaque appel (`frontend/src/middleware.ts`). Mettre le
port 3000 sur le tailnet, c'est donc donner la machine entière à tout appareil du tailnet : un lien « Cloudflare »
nu fait exactement cela. Cette porte-ci est le seul chemin vers le Cockpit, et elle ne s'ouvre qu'à un appareil que
l'opérateur a apparié **et** à qui il a accordé la portée `complet` (`appareils.PORTEE_COMPLET`).

## Comment un téléphone entre

1. L'application, avec son jeton d'appareil, demande un **billet** sur la porte mobile (`POST /mobile/os/ticket`,
   portée `complet`). Un billet vaut 60 s et sert une fois.
2. Elle ouvre `…:8443/_hermes/entree?t=<billet>`. La porte l'échange contre un cookie de session
   (`HttpOnly`, `Secure`, `SameSite=Strict`) et redirige vers le Cockpit.
   La porte y ajoute un manifeste et une icône : le Cockpit s'installe comme une application web, sans barre de
   navigateur (`/_hermes/manifeste`, injecté dans les pages HTML).
3. Chaque requête, HTTP comme WebSocket, rejuge le cookie **et l'appareil** : une révocation, ou le retrait de la
   portée, coupe l'accès à la requête suivante (et ferme les WebSocket ouvertes en moins de 15 s).

## Ce que la porte réécrit

Vers Next, `Host` et `Origin` valent ceux du poste (`localhost:3000`) : le middleware du Cockpit et la liste des
origines du backend (`HERMES_CORS_ORIGINS`) restent tels qu'ils sont, sans rien desserrer pour un nom `ts.net`. Le
garde contre le rebinding DNS n'est pas perdu : c'est ici que `Host` est jugé (`hote_autorise`). Les redirections de
Next (`Location`) sont ramenées à l'adresse publique, et le cookie de la porte n'est jamais transmis au Cockpit.

## Où elle peut écouter

Comme la porte mobile : boucle locale ou adresse Tailscale, jamais `0.0.0.0`.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger(__name__)

HOTE_DEFAUT = "127.0.0.1"
PORT_DEFAUT = 8021
AMONT_DEFAUT = "http://127.0.0.1:3000"
#: Ce que le Cockpit croit être : le middleware et la liste des origines du backend le connaissent déjà.
HOTE_AMONT = "localhost:3000"
ORIGINE_AMONT = "http://localhost:3000"

COOKIE = "hermes_os"
DUREE_BILLET_S = 60.0
#: Aussi longue que le jeton de rafraîchissement de l'appareil : l'application installée s'ouvre sans repasser par
#: l'appli Hermes. Ce qui coupe l'accès, c'est la révocation ou le retrait de `complet`, rejugés à chaque requête.
DUREE_SESSION_S = 30 * 86400.0
VERIFICATION_WS_S = 15.0

_SAUTS = frozenset({b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"te", b"trailers",
                    b"transfer-encoding", b"upgrade"})


class Sessions:
    """Billets à usage unique et sessions, en mémoire : un redémarrage du backend referme les accès, ce qui est voulu."""

    def __init__(self, horloge: Callable[[], float] = time.time):
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._billets: dict[str, tuple[str, float]] = {}
        self._sessions: dict[str, tuple[str, float]] = {}

    def emettre_billet(self, appareil_id: str) -> str:
        billet = secrets.token_urlsafe(32)
        maintenant = self._horloge()
        with self._verrou:
            self._billets = {k: v for k, v in self._billets.items() if v[1] > maintenant}
            self._billets[billet] = (appareil_id, maintenant + DUREE_BILLET_S)
        return billet

    def echanger(self, billet: str) -> Optional[str]:
        """Le billet contre une session ; il est consommé même s'il est périmé."""
        maintenant = self._horloge()
        with self._verrou:
            entree = self._billets.pop(billet or "", None)
            if entree is None or entree[1] <= maintenant:
                return None
            sid = secrets.token_urlsafe(32)
            self._sessions = {k: v for k, v in self._sessions.items() if v[1] > maintenant}
            self._sessions[sid] = (entree[0], maintenant + DUREE_SESSION_S)
        return sid

    def appareil_de(self, sid: str):
        """L'appareil de cette session s'il est toujours apparié, non révoqué et titulaire de `complet`."""
        from backend.mobile.appareils import PORTEE_COMPLET, registre

        with self._verrou:
            entree = self._sessions.get(sid or "")
        if entree is None or entree[1] <= self._horloge():
            return None
        appareil = registre().obtenir(entree[0])
        if appareil is None or not appareil.actif or PORTEE_COMPLET not in appareil.portees:
            return None
        return appareil

    def fermer(self, sid: str) -> None:
        with self._verrou:
            self._sessions.pop(sid or "", None)


_sessions = Sessions()


def sessions() -> Sessions:
    return _sessions


def remplacer_sessions(nouvelles: Optional[Sessions]) -> None:
    global _sessions
    _sessions = nouvelles or Sessions()


def url_publique() -> str:
    """`https://<machine>.<tailnet>.ts.net:8443`, ou vide tant que l'opérateur ne l'a pas posée."""
    explicite = os.environ.get("HERMES_MOBILE_OS_URL", "").strip().rstrip("/")
    if explicite:
        return explicite
    base = os.environ.get("HERMES_MOBILE_URL", "").strip().rstrip("/")
    return f"{base}:8443" if base.startswith("https://") else ""


def hote_autorise(hote: str) -> bool:
    """Le `Host` qu'un navigateur peut légitimement présenter ici : le nom public, la boucle locale ou le tailnet."""
    nom = hote.lower().rsplit(":", 1)[0] if not hote.startswith("[") else hote.lower().split("]")[0] + "]"
    publique = urlsplit(url_publique()).hostname or ""
    if publique and nom == publique.lower():
        return True
    from backend.mobile.liaison import HOTE_COCKPIT

    if nom in ("localhost", "127.0.0.1", "[::1]", HOTE_COCKPIT):
        return True
    from backend.mobile.porte import hote_autorise as ecoute_autorisee

    return nom.endswith(".ts.net") or ecoute_autorisee(nom.strip("[]"))


def _entetes(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}


def _schema(entetes: dict[str, str]) -> str:
    """La liaison sans compte chiffre elle-même : dans l'application, la page est en http sur `*.localhost`."""
    from backend.mobile.liaison import HOTE_COCKPIT

    return "http" if entetes.get("host", "").lower() == HOTE_COCKPIT else "https"


def _session_du_cookie(entetes: dict[str, str]) -> str:
    c: SimpleCookie = SimpleCookie()
    with contextlib.suppress(Exception):
        c.load(entetes.get("cookie", ""))
    m = c.get(COOKIE)
    return m.value if m else ""


async def _repondre(send, statut: int, corps: bytes, type_: str, extra: Optional[list[tuple[bytes, bytes]]] = None):
    entetes = [(b"content-type", type_.encode()), (b"content-length", str(len(corps)).encode()),
               (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
               (b"cache-control", b"no-store")]
    await send({"type": "http.response.start", "status": statut, "headers": entetes + (extra or [])})
    await send({"type": "http.response.body", "body": corps})


_PAGE_REFUS = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
               "<title>Hermes</title><body style='font:16px system-ui;background:#0b0d10;color:#e8e2d8;padding:2rem'>"
               "<h1 style='font-size:1.2rem'>Accès fermé</h1><p>La session est absente ou expirée. Rouvre le Cockpit "
               "depuis l'application Hermes (bouton « Hermes OS »).</p>").encode()


# ── Le Cockpit comme application web ─────────────────────────────────────

_RACINE_ICONES = Path(__file__).resolve().parents[2] / "mobile"
_MANIFESTE = json.dumps({
    "name": "Hermes OS", "short_name": "Hermes OS", "description": "Hermes OS à distance, au complet",
    "start_url": "/", "scope": "/", "display": "standalone", "orientation": "any",
    "background_color": "#080a0d", "theme_color": "#080a0d", "lang": "fr",
    "icons": [{"src": "/_hermes/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
              {"src": "/_hermes/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
}).encode()
#: Un service worker minimal : il ne met rien en cache (un Cockpit servi d'un cache serait un état faux présenté
#: comme vrai) ; il rend l'application installable sur les Chrome qui l'exigent encore.
_SW = b"self.addEventListener('install',()=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));self.addEventListener('fetch',()=>{});"
#: Pas de redirection HTTP : ouverte depuis l'application Jarvis, l'entrée arrive d'Android, et une redirection garde cette
#: origine étrangère, donc le navigateur retient le cookie `SameSite=Strict` qu'il vient de recevoir (« Accès fermé »,
#: 2026-11-05). Une navigation partie de cette page-ci est de même site.
_PASSAGE = b'<!doctype html><meta http-equiv="refresh" content="0;url=/"><title>Hermes OS</title>'
#: L'écran demandé par le téléphone (« Décider » sur un travail de l'Atelier). Des lettres et des chiffres seulement : la
#: valeur entre dans une page HTML et dans une adresse, elle ne peut ni sortir de l'attribut, ni mener ailleurs.
_VUE_SURE = re.compile(r"[a-z]{2,24}")
_CIBLE_SURE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def page_de_passage(vue: str, cible: str = "") -> bytes:
    if not _VUE_SURE.fullmatch(vue):
        return _PASSAGE
    suite = f"&amp;onglet={cible}" if _CIBLE_SURE.fullmatch(cible) else ""
    return _PASSAGE.replace(b"url=/", f"url=/dashboard?vue={vue}{suite}".encode())


_INJECTION = (b'<link rel="manifest" href="/_hermes/manifeste"><meta name="theme-color" content="#080a0d">'
              b'<meta name="mobile-web-app-capable" content="yes">'
              b"<script>if('serviceWorker' in navigator)navigator.serviceWorker.register('/_hermes/sw.js',{scope:'/'}).catch(function(){})</script>")


def _icone(nom: str):
    def lire():
        return (_RACINE_ICONES / nom).read_bytes(), "image/png"
    return lire


#: Servis sans cookie : le navigateur lit le manifeste et l'icône sans identifiants, et rien n'y est secret.
_ACTIFS_PUBLICS = {
    "/_hermes/manifeste": lambda: (_MANIFESTE, "application/manifest+json"),
    "/_hermes/sw.js": lambda: (_SW, "text/javascript; charset=utf-8"),
    "/_hermes/icone-192.png": _icone("icone-192.png"),
    "/_hermes/icone-512.png": _icone("icone-512.png"),
}


def injecter_manifeste(html: bytes) -> bytes:
    """Ajoute le manifeste à une page du Cockpit, avant `</head>` ; une page sans `<head>` reste telle quelle."""
    i = html.lower().find(b"</head>")
    return html if i < 0 else html[:i] + _INJECTION + html[i:]


class PorteComplete:
    def __init__(self, amont: str = AMONT_DEFAUT, *, registre_sessions: Optional[Sessions] = None):
        self._amont = amont.rstrip("/")
        self._sessions = registre_sessions
        self._client = None

    @property
    def _s(self) -> Sessions:
        return self._sessions or sessions()

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=5.0), follow_redirects=False)
        return self._client

    async def __call__(self, scope, receive, send):
        genre = scope["type"]
        if genre == "lifespan":
            message = await receive()
            while message["type"] != "lifespan.shutdown":
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                message = await receive()
            if self._client is not None:
                await self._client.aclose()
            await send({"type": "lifespan.shutdown.complete"})
            return
        entetes = _entetes(scope)
        if not hote_autorise(entetes.get("host", "")):
            if genre == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            return await _repondre(send, 421, b"hote refuse", "text/plain")
        if genre == "http":
            chemin = scope.get("path", "")
            if chemin == "/_hermes/entree" and scope.get("method") == "GET":
                return await self._entrer(scope, send)
            if chemin in _ACTIFS_PUBLICS and scope.get("method") in ("GET", "HEAD"):
                return await _repondre(send, 200, *_ACTIFS_PUBLICS[chemin]())
            if chemin == "/_hermes/sortie":
                self._s.fermer(_session_du_cookie(entetes))
                return await _repondre(send, 200, b"ok", "text/plain", [(b"set-cookie", self._cookie("", 0))])
            if not self._origine_saine(scope, entetes):
                return await _repondre(send, 403, b"origine refusee", "text/plain")
            if self._s.appareil_de(_session_du_cookie(entetes)) is None:
                return await _repondre(send, 401, _PAGE_REFUS, "text/html; charset=utf-8")
            return await self._relayer_http(scope, receive, send, entetes)
        if genre == "websocket":
            sid = _session_du_cookie(entetes)
            if self._s.appareil_de(sid) is None:
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            return await self._relayer_ws(scope, receive, send, entetes, sid)

    @staticmethod
    def _cookie(valeur: str, duree: int) -> bytes:
        return (f"{COOKIE}={valeur}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age={duree}").encode()

    @staticmethod
    def _origine_saine(scope, entetes: dict[str, str]) -> bool:
        """Une requête qui change quelque chose ne vient que de la page elle-même (SameSite=Strict le garantit déjà
        pour le cookie ; on le redit pour un navigateur qui l'ignorerait)."""
        if scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return True
        origine = entetes.get("origin")
        return not origine or urlsplit(origine).netloc.lower() == entetes.get("host", "").lower()

    async def _entrer(self, scope, send):
        demande = {k: v[0] for k, v in parse_qs(scope.get("query_string", b"").decode()).items()}
        sid = self._s.echanger(demande.get("t", ""))
        if sid is None:
            return await _repondre(send, 401, _PAGE_REFUS, "text/html; charset=utf-8")
        await _repondre(send, 200, page_de_passage(demande.get("vue", ""), demande.get("cible", "")), "text/html; charset=utf-8",
                        [(b"set-cookie", self._cookie(sid, int(DUREE_SESSION_S)))])

    # ── HTTP ────────────────────────────────────────────────────────────

    def _entetes_amont(self, scope, entetes_bruts) -> list[tuple[bytes, bytes]]:
        # Pas de compression en amont (boucle locale) : on doit pouvoir lire une page HTML pour y poser le manifeste.
        sortie: list[tuple[bytes, bytes]] = [(b"host", HOTE_AMONT.encode()), (b"accept-encoding", b"identity")]
        for k, v in entetes_bruts:
            if k in _SAUTS or k in (b"host", b"origin", b"cookie", b"referer", b"accept-encoding"):
                continue
            sortie.append((k, v))
        if any(k == b"origin" for k, _ in entetes_bruts):
            sortie.append((b"origin", ORIGINE_AMONT.encode()))
        cookies = [c.strip() for k, v in entetes_bruts if k == b"cookie" for c in v.decode("latin-1").split(";")
                   if c.strip() and not c.strip().startswith(COOKIE + "=")]
        if cookies:
            sortie.append((b"cookie", "; ".join(cookies).encode("latin-1")))
        return sortie

    async def _relayer_http(self, scope, receive, send, entetes):
        import httpx

        url = self._amont + scope["raw_path"].decode("latin-1")
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode("latin-1")
        public = f"{_schema(entetes)}://{entetes.get('host', '')}"
        a_un_corps = scope["method"] not in ("GET", "HEAD") or any(
            k in (b"content-length", b"transfer-encoding") for k, _ in scope["headers"])

        async def corps():
            while True:
                m = await receive()
                if m["type"] == "http.request":
                    if m.get("body"):
                        yield m["body"]
                    if not m.get("more_body"):
                        return
                elif m["type"] == "http.disconnect":
                    return

        try:
            requete = self._http().build_request(scope["method"], url,
                                                 headers=self._entetes_amont(scope, scope["headers"]),
                                                 content=corps() if a_un_corps else None)
            reponse = await self._http().send(requete, stream=True)
        except httpx.HTTPError as exc:
            logger.warning("porte complète : le Cockpit ne répond pas (%s)", exc.__class__.__name__)
            return await _repondre(send, 502, b"Le Cockpit ne repond pas sur le PC.", "text/plain")
        try:
            sortie = []
            for k, v in reponse.headers.raw:
                if k.lower() in _SAUTS:
                    continue
                if k.lower() == b"location":
                    v = v.replace(ORIGINE_AMONT.encode(), public.encode())
                sortie.append((k, v))
            type_ = reponse.headers.get("content-type", "")
            if reponse.status_code == 200 and type_.startswith("text/html") and scope["method"] == "GET":
                page = injecter_manifeste(await reponse.aread())
                sortie = [(k, v) for k, v in sortie if k.lower() not in (b"content-length", b"content-encoding")]
                sortie.append((b"content-length", str(len(page)).encode()))
                await send({"type": "http.response.start", "status": 200, "headers": sortie})
                return await send({"type": "http.response.body", "body": page})
            await send({"type": "http.response.start", "status": reponse.status_code, "headers": sortie})
            async for morceau in reponse.aiter_raw():
                await send({"type": "http.response.body", "body": morceau, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await reponse.aclose()

    # ── WebSocket ───────────────────────────────────────────────────────

    async def _relayer_ws(self, scope, receive, send, entetes, sid: str):
        import websockets

        await receive()  # websocket.connect
        offerts = [p.strip() for p in entetes.get("sec-websocket-protocol", "").split(",") if p.strip()]
        chemin = scope["raw_path"].decode("latin-1")
        if scope.get("query_string"):
            chemin += "?" + scope["query_string"].decode("latin-1")
        hote, _, port = urlsplit(self._amont).netloc.partition(":")
        try:
            async with websockets.connect(f"ws://{HOTE_AMONT}{chemin}", host=hote, port=int(port or 80),
                                          origin=ORIGINE_AMONT, subprotocols=offerts or None, max_size=None,
                                          open_timeout=10) as amont:
                await send({"type": "websocket.accept", "subprotocol": amont.subprotocol})

                async def montant():
                    while True:
                        m = await receive()
                        if m["type"] == "websocket.disconnect":
                            return
                        if m.get("text") is not None:
                            await amont.send(m["text"])
                        elif m.get("bytes") is not None:
                            await amont.send(m["bytes"])

                async def descendant():
                    async for m in amont:
                        await send({"type": "websocket.send", **({"text": m} if isinstance(m, str) else {"bytes": m})})

                async def veilleur():
                    while self._s.appareil_de(sid) is not None:
                        await asyncio.sleep(VERIFICATION_WS_S)

                taches = [asyncio.create_task(f()) for f in (montant, descendant, veilleur)]
                try:
                    await asyncio.wait(taches, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for t in taches:
                        t.cancel()
                    await asyncio.gather(*taches, return_exceptions=True)
                with contextlib.suppress(Exception):
                    await send({"type": "websocket.close", "code": 1000})
        except Exception as exc:  # noqa: BLE001 — l'amont absent ou refusé ferme la socket, il ne plante pas la porte
            logger.info("porte complète : WebSocket %s fermée (%s)", scope.get("path"), exc.__class__.__name__)
            with contextlib.suppress(Exception):
                await send({"type": "websocket.close", "code": 1011})


# ── L'écouteur ─────────────────────────────────────────────────────────

_serveur = None
_tache: Optional[asyncio.Task] = None


def configuration() -> tuple[str, int]:
    hote = os.environ.get("HERMES_MOBILE_OS_HOST", HOTE_DEFAUT).strip() or HOTE_DEFAUT
    try:
        port = int(os.environ.get("HERMES_MOBILE_OS_PORT", str(PORT_DEFAUT)).strip())
    except ValueError:
        port = PORT_DEFAUT
    return hote, port


async def demarrer() -> Optional[str]:
    """Lance la porte complète ; rend son adresse, ou `None`. `HERMES_MOBILE_OS_PORT=0` la désactive."""
    global _serveur, _tache
    import uvicorn

    from backend.mobile.porte import _ServeurSansSignaux, hote_autorise as ecoute_autorisee

    hote, port = configuration()
    if port == 0:
        logger.info("porte complète désactivée (HERMES_MOBILE_OS_PORT=0)")
        return None
    if not ecoute_autorisee(hote):
        logger.error("porte complète NON démarrée : %s n'est ni la boucle locale ni une adresse Tailscale", hote)
        return None
    amont = os.environ.get("HERMES_MOBILE_OS_AMONT", AMONT_DEFAUT)
    config = uvicorn.Config(PorteComplete(amont), host=hote, port=port, lifespan="off", log_level="warning",
                            access_log=False, proxy_headers=False, ws="websockets")
    _serveur = _ServeurSansSignaux(config)
    _tache = asyncio.create_task(_serveur.serve(), name="porte-complete")
    # Un port pris fait sortir uvicorn par `SystemExit` : la tâche l'avale ici, le rapport vient plus bas.
    _tache.add_done_callback(lambda t: t.cancelled() or t.exception())
    for _ in range(50):
        if _serveur.started or _tache.done():
            break
        await asyncio.sleep(0.02)
    if not _serveur.started:
        logger.error("porte complète : écoute impossible sur %s:%s", hote, port)
        return None
    logger.info("porte complète à l'écoute sur http://%s:%s (Tailscale : tailscale serve --https=8443)", hote, port)
    return f"http://{hote}:{port}"


async def arreter() -> None:
    global _serveur, _tache
    if _serveur is not None:
        _serveur.should_exit = True
    if _tache is not None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(_tache, timeout=5)
    _serveur = _tache = None
