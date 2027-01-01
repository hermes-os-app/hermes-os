"""Juger une requête portant un jeton d'appareil (§9.3b Lot A).

Appelé par `GardeJeton` (`backend/security/jeton_api.py`) dès qu'un jeton
`hmd_` est présenté. Un jeton d'appareil n'est **jamais** comparé au jeton
d'API, et une origine du Cockpit ne lui ajoute rien : il vaut ce que sa
matrice dit, et rien de plus.

## Le jeton sur une WebSocket

Un navigateur ne pose pas d'en-tête sur une WebSocket. Le jeton voyage donc
dans `Sec-WebSocket-Protocol` (`hermes, bearer.<jeton>`), et non dans
l'URL : une URL finit dans les journaux d'accès d'uvicorn et de Tailscale.
Le navigateur exige en retour que le serveur choisisse l'un des protocoles
offerts, faute de quoi il ferme la socket qu'il vient d'ouvrir ; la garde
ajoute donc `hermes` à l'`accept` des routes, qui l'ignorent.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from backend.mobile import matrice
from backend.mobile.appareils import PREFIXE_ACCES, Appareil, registre

logger = logging.getLogger(__name__)

SOUS_PROTOCOLE = "hermes"
_PREFIXE_SOUS_PROTOCOLE = "bearer."

#: Sans jeton : l'appariement et le rafraîchissement sont précisément ce qui
#: en donne un. Chacun se garde lui-même (code à usage unique et plafond
#: d'échecs ; rotation du jeton de rafraîchissement ; clé d'une notification,
#: valable une fois et pour une demande, `accord_direct.py`).
CHEMINS_PUBLICS = frozenset({"/api/v1/mobile/pair", "/api/v1/mobile/auth", "/api/v1/mobile/notification/decision"})


@dataclass(frozen=True)
class Verdict:
    autorise: bool
    statut: int = 200
    raison: str = ""
    appareil: Optional[Appareil] = None


def est_jeton_appareil(jeton: str) -> bool:
    return jeton.startswith(PREFIXE_ACCES)


def jeton_sous_protocole(entetes: dict[str, str]) -> str:
    for brut in entetes.get("sec-websocket-protocol", "").split(","):
        brut = brut.strip()
        if brut.startswith(_PREFIXE_SOUS_PROTOCOLE):
            return brut[len(_PREFIXE_SOUS_PROTOCOLE):]
    return ""


def juger(methode: str, chemin: str, jeton: str) -> Verdict:
    appareil = registre().authentifier(jeton)
    if appareil is None:
        return Verdict(False, 401, "jeton d'appareil absent, expiré ou révoqué")
    if not matrice.autorise(methode, chemin, appareil.portees):
        # Journalisé : un refus de portée est soit un client à corriger,
        # soit un appareil qui cherche ce qu'on ne lui a pas donné.
        logger.warning("appareil %s (%s) refusé : %s %s", appareil.id[:8],
                       appareil.nom, methode, chemin)
        return Verdict(False, 403, "hors des portées de cet appareil", appareil)
    return Verdict(True, appareil=appareil)


def avec_sous_protocole(send):
    """Enveloppe `send` pour que l'`accept` choisisse `hermes`."""
    async def envoyer(message):
        if message.get("type") == "websocket.accept" and not message.get("subprotocol"):
            message = {**message, "subprotocol": SOUS_PROTOCOLE}
        await send(message)
    return envoyer
