"""Jeton d'API local (§9.3 Lot C, item 11).

## Le défaut exact

Le backend écoute sur `127.0.0.1:8000` sans aucune authentification.
« Loopback » ne veut pas dire « seul l'opérateur » : **toute page web
ouverte dans son navigateur** peut y poster. Un `fetch` en `text/plain`
ou un formulaire est une requête « simple », sans prévol CORS — le
navigateur l'envoie, seule la *lecture* de la réponse est bloquée. Et les
WebSocket ne sont soumises à aucune politique d'origine : une page tierce
pouvait lire le flux d'événements en entier.

§9.4 en fait un prérequis : une route qui écrit une clé d'API sans jeton
laisserait un site remplacer la clé de l'opérateur par la sienne.

## La règle

* HTTP : jeton exigé (`X-Hermes-Token` ou `Authorization: Bearer`), sauf
  les deux sondes de vie en lecture (`/health`, `/api/v1/health`), que le
  script de session interroge avant que quoi que ce soit n'ait de jeton.
* WebSocket : jeton **ou** en-tête `Origin` dans la liste des origines du
  Cockpit. Un navigateur envoie toujours `Origin` sur une WebSocket et une
  page ne peut pas le falsifier ; le Cockpit, qui ne peut pas poser
  d'en-tête sur une WebSocket, passe donc par son origine, et une page
  tierce est refusée par la sienne.

Le Cockpit ne détient jamais le jeton : le proxy Next
(`frontend/src/middleware.ts`) l'ajoute côté serveur, après avoir refusé
toute requête que le navigateur marque comme venue d'un autre site.

## Où vit le jeton

`~/.config/hermes-os/api_token`, créé au premier démarrage en 0600.
`HERMES_API_TOKEN` le remplace (tests, déploiement). Il n'existe **aucun
interrupteur** qui désactive la vérification : un drapeau « off » finit
toujours par rester posé.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

ENTETE = "x-hermes-token"

# Lecture seule, et rien d'autre qu'un « je suis vivant » : le script de
# session (`hermes-os-session`) les sonde avant d'ouvrir le Cockpit.
_SONDES_PUBLIQUES = frozenset({"/health", "/api/v1/health"})
_PREFIXE_RELAIS = "/api/v1/relais-agent/"
# Hermes Mobile (§9.3b) — dupliqués de `backend.mobile` plutôt qu'importés :
# ce module est chargé avant tout le reste et doit le rester.
_PREFIXE_APPAREIL = "hmd_"
_CHEMINS_APPARIEMENT = frozenset({"/api/v1/mobile/pair", "/api/v1/mobile/auth"})


def chemin_jeton() -> Path:
    explicite = os.environ.get("HERMES_API_TOKEN_FILE", "").strip()
    if explicite:
        return Path(explicite)
    base = os.environ.get("XDG_CONFIG_HOME", "").strip() or str(Path.home() / ".config")
    return Path(base) / "hermes-os" / "api_token"


def jeton(chemin: Path | None = None) -> str:
    """Le jeton courant, créé s'il n'existe pas encore."""
    env = os.environ.get("HERMES_API_TOKEN", "").strip()
    if env:
        return env
    chemin = chemin or chemin_jeton()
    try:
        valeur = chemin.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        valeur = ""
    if valeur:
        # Un jeton lisible par le groupe ou les autres n'est plus un secret
        # d'utilisateur. On resserre plutôt que refuser : c'est l'opérateur
        # qui a élargi les droits, pas un attaquant.
        mode = chemin.stat().st_mode
        # Windows n'a pas ces droits : `chmod` n'y change rien, et l'avertissement remplissait le journal à chaque appel du téléphone.
        if os.name != "nt" and mode & (stat.S_IRWXG | stat.S_IRWXO):
            os.chmod(chemin, 0o600)
            logger.warning("jeton d'API : droits %o resserrés à 0600 (%s)",
                           stat.S_IMODE(mode), chemin)
        return valeur
    chemin.parent.mkdir(parents=True, exist_ok=True)
    valeur = secrets.token_urlsafe(32)
    # Écrit à côté puis lié : le fichier n'existe jamais à moitié écrit.
    # Le backend et le lanceur du frontend (`packaging/omarchy/
    # hermes-os-frontend`) peuvent le créer en même temps ; `link` échoue
    # pour le second, qui relit celui du premier.
    fd, provisoire = tempfile.mkstemp(dir=chemin.parent, prefix=".api_token.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(valeur + "\n")
        try:
            os.link(provisoire, chemin)
        except FileExistsError:
            return chemin.read_text(encoding="utf-8").strip()
    finally:
        os.unlink(provisoire)
    logger.info("jeton d'API créé : %s", chemin)
    return valeur


def _entetes(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers") or []}


def jeton_presente(entetes: dict[str, str]) -> str:
    direct = entetes.get(ENTETE, "").strip()
    if direct:
        return direct
    auth = entetes.get("authorization", "").strip()
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    return ""


class GardeJeton:
    """Middleware ASGI pur : il voit HTTP **et** WebSocket, ce qu'un
    `BaseHTTPMiddleware` de Starlette ne fait pas."""

    def __init__(self, app, *, origines: Iterable[str] = (),
                 toute_origine: bool = False, source=jeton):
        self.app = app
        self._origines = frozenset(o.rstrip("/") for o in origines)
        self._toute_origine = toute_origine
        self._source = source
        self._attendu: bytes | None = None

    def _valide(self, presente: str) -> bool:
        if not presente:
            return False
        # Lu une fois, au premier appel plutôt qu'à l'import : un test qui
        # pose `HERMES_API_TOKEN` avant sa première requête est honoré. Une
        # rotation du fichier demande un redémarrage, comme toute config.
        if self._attendu is None:
            self._attendu = self._source().encode()
        return hmac.compare_digest(presente.encode(), self._attendu)

    async def __call__(self, scope, receive, send):
        genre = scope["type"]
        if genre == "http":
            if (scope["path"] in _SONDES_PUBLIQUES
                    and scope["method"] in ("GET", "HEAD")):
                return await self.app(scope, receive, send)
            presente = jeton_presente(_entetes(scope))
            if presente.startswith(_PREFIXE_APPAREIL):
                return await _appareil_http(self.app, scope, receive, send, presente)
            if self._valide(presente):
                return await self.app(scope, receive, send)
            if (scope["path"] in _CHEMINS_APPARIEMENT
                    and scope["method"] == "POST"):
                # Hermes Mobile (§9.3b) : obtenir un jeton d'appareil ne
                # peut pas en exiger un. Ces deux routes se gardent seules.
                return await self.app(scope, receive, send)
            if scope["path"].startswith(_PREFIXE_RELAIS):
                # Le relais d'inférence de Hermes Agent se garde lui-même :
                # jeton de session dans le chemin, boucle locale seulement
                # (`backend/runtime/relais_agent.py`). Donner le jeton d'API
                # à l'agent lui ouvrirait toute l'API.
                return await self.app(scope, receive, send)
            return await _refuser_http(send)
        if genre == "websocket":
            entetes = _entetes(scope)
            origine = entetes.get("origin", "").rstrip("/")
            from backend.mobile.garde import jeton_sous_protocole

            appareil = jeton_presente(entetes) or jeton_sous_protocole(entetes)
            if appareil.startswith(_PREFIXE_APPAREIL):
                # Jugé sur sa matrice seule : une origine du Cockpit ne
                # donne rien de plus à un jeton d'appareil.
                return await _appareil_ws(self.app, scope, receive, send, appareil)
            if self._valide(jeton_presente(entetes)) or (
                    origine and (self._toute_origine or origine in self._origines)):
                return await self.app(scope, receive, send)
            # Refus avant `accept` : le client reçoit un 403 de poignée de
            # main, pas une socket ouverte puis fermée.
            await receive()
            logger.warning("WebSocket refusée : %s, origine %r",
                           scope.get("path"), origine or None)
            return await send({"type": "websocket.close", "code": 1008})
        return await self.app(scope, receive, send)


async def _appareil_http(app, scope, receive, send, presente: str):
    from backend.mobile.garde import juger

    verdict = juger(scope["method"], scope["path"], presente)
    if not verdict.autorise:
        return await _refuser_http(send, verdict.statut, verdict.raison)
    scope.setdefault("state", {})["hermes_appareil"] = verdict.appareil
    return await app(scope, receive, send)


async def _appareil_ws(app, scope, receive, send, presente: str):
    from backend.mobile.garde import avec_sous_protocole, juger

    verdict = juger("WS", scope["path"], presente)
    if not verdict.autorise:
        await receive()
        return await send({"type": "websocket.close", "code": 1008})
    scope.setdefault("state", {})["hermes_appareil"] = verdict.appareil
    return await app(scope, receive, avec_sous_protocole(send))


async def _refuser_http(send, statut: int = 401,
                        detail: str = "jeton d'API absent ou invalide") -> None:
    corps = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": statut,
                "headers": [(b"content-type", b"application/json"),
                            (b"www-authenticate", b"Bearer"),
                            (b"content-length", str(len(corps)).encode())]})
    await send({"type": "http.response.body", "body": corps})
