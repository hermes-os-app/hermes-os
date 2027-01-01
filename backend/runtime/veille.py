"""Les résidents CPU à la demande : savoir qu'un service dort sans le réveiller (2026-11-12).

L'embedding et Decide sont activés par leur socket systemd (`packaging/omarchy/hermes-os-*.socket`) : le port reste
ouvert, le service démarre à la première connexion et s'arrête après un temps sans appel. Résidents, ils tenaient leur
mémoire toute la journée ; au repos, le noyau la poussait dans le zram, qui prenait la RAM dont Gyro a besoin pour
garder ses experts en cache (8,5 Gio de zram, Gyro à 7 tok/s au lieu de 33).

Une sonde de santé qui se connecte au port public réveille le service : `/system/models` le faisait toutes les 10 s.
Un service endormi derrière une socket qui écoute est disponible — la prochaine vraie requête le réveillera.
"""
from __future__ import annotations

import json
import time
from typing import Optional

from backend.core.plateforme import WINDOWS

#: Le port public de chaque résident à la demande, et sa socket.
SOCKETS = {8095: "hermes-os-embedding.socket", 8096: "hermes-os-resume.socket", 8099: "hermes-os-decide.socket"}


#: Sous Windows, `installer/a_la_demande.py` tient ces ports et dit toutes les 20 s lesquels, dans ce fichier.
_RELAIS_MUET_S = 90


def _relais_windows(port: int) -> Optional[dict]:
    from backend.core.etat import racine

    try:
        d = json.loads((racine() / "petits-services.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d.get("services", {}).get(str(port)) if time.time() - float(d.get("vu") or 0) < _RELAIS_MUET_S else None


def _actif(unite: str) -> bool:
    # Le lecteur du diagnostic : un seul endroit lance `systemctl` (`test_surveillance_branchee`).
    from backend.diagnostic import _systemctl

    return _systemctl("is-active", unite) == "active"


def endormi(port: int) -> bool:
    """Vrai si le résident de `port` dort derrière une socket qui écoute : disponible sans être réveillé.
    Faux s'il tourne (la sonde HTTP habituelle s'applique) ou si rien ne l'activera (pas de socket)."""
    if WINDOWS:
        s = _relais_windows(int(port))
        return s is not None and not s.get("tourne")
    socket = SOCKETS.get(int(port))
    if socket is None or not _actif(socket):
        return False
    return not _actif(socket.removesuffix(".socket") + ".service")


def a_la_demande(port: int) -> bool:
    """Vrai si une socket écoute pour `port` : le service est disponible, qu'il dorme ou tourne, sans le sonder.

    13 novembre 2026 : `disponible()` ne sondait plus un service endormi, mais sondait `/health` toutes les 10 s un service
    éveillé. Chaque sonde remettait à zéro son délai de veille (900 s) : l'embedding (6,2 Gio) tournait depuis 20 h et Decide
    (3 Gio) aussi, et Gyro (22,8 Gio avec son cache) était refusé faute de RAM."""
    if WINDOWS:
        return _relais_windows(int(port)) is not None
    socket = SOCKETS.get(int(port))
    return socket is not None and _actif(socket)
