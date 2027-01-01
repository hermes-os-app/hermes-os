"""Accorder ou refuser depuis la notification, sans ouvrir l'application.

Une notification n'a pas le jeton de l'appareil : le système l'affiche alors que la page est fermée. Elle reçoit donc une clé à elle,
tirée au sort, qui ne vaut que pour cette demande, cet appareil, une fois, dix minutes. La charge est chiffrée pour ce seul navigateur.

Une action grave n'a pas de bouton : un pouce qui glisse sur un écran verrouillé n'est pas une décision. Elle s'ouvre dans l'application.
"""
from __future__ import annotations

import secrets
import threading
import time
from typing import Any

DUREE_S = 600.0
_cles: dict[str, tuple[str, str, float]] = {}
_verrou = threading.Lock()


def grave(demande: dict[str, Any], action: str = "") -> bool:
    """Dans le doute, grave."""
    from backend.security.annonce_accord import niveau_de_risque
    from backend.security.choix_outils import GRAVES

    genre = str(demande.get("action_type") or "")
    if genre == "system_command":
        from backend.security.regles_permanentes import jamais_par_regle

        racine = str(demande.get("target_path") or "")
        return not racine or bool(jamais_par_regle(str(demande.get("description") or "").split(": ", 1)[-1], racine))
    if genre == "cockpit_action":
        from backend.mcp_server.cockpit import _PAR_NOM

        return action not in _PAR_NOM or action in GRAVES
    return niveau_de_risque(genre) == "élevé"


def cle_pour(approbation_id: str, appareil_id: str, action: str = "") -> str:
    """« » quand la demande n'existe plus, ou qu'elle ne se décide pas d'un pouce."""
    from backend.security.porte_execution import statut_de

    demande = statut_de(approbation_id) if approbation_id else None
    if not demande or demande.get("status") != "pending" or grave(demande, action):
        return ""
    cle, maintenant = secrets.token_urlsafe(32), time.time()
    with _verrou:
        for vieille in [c for c, v in _cles.items() if v[2] <= maintenant]:
            del _cles[vieille]
        _cles[cle] = (approbation_id, appareil_id, maintenant + DUREE_S)
    return cle


def depenser(cle: str) -> tuple[str, str]:
    """`(demande, appareil)`. La clé meurt ici, même si la suite échoue."""
    with _verrou:
        trouve = _cles.pop(cle, None)
        if trouve:  # les autres téléphones prévenus de la même demande : elle est tranchée
            for autre in [c for c, v in _cles.items() if v[0] == trouve[0]]:
                del _cles[autre]
    if trouve is None or trouve[2] <= time.time():
        raise LookupError("cette notification a déjà servi, ou date de plus de dix minutes")
    return trouve[0], trouve[1]
