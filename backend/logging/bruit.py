"""Ce que le journal du service ne garde pas : le va-et-vient ordinaire.

journald plafonne à 100 Mo. Le 2026-12-23, trois jours le remplissaient : une ligne par interrogation du Cockpit, une par
sonde de santé de llama-server, une par ping MCP. L'échec du 21 décembre en sortait déjà. Un appel qui réussit ne dit rien ;
un appel refusé ou en erreur reste écrit.
"""
from __future__ import annotations

import logging

#: Leurs messages INFO annoncent chaque requête, réussie comprise. Leurs avertissements restent.
_BAVARDS = ("httpx", "httpcore", "mcp.server.lowlevel.server", "mcp.server.streamable_http", "faster_whisper")


class SansSucces(logging.Filter):
    """uvicorn.access : `args` = (client, méthode, chemin, version, statut)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        try:
            return int(args[4]) >= 400  # type: ignore[call-overload]
        except (TypeError, ValueError):
            return True


def taire() -> None:
    for nom in _BAVARDS:
        logging.getLogger(nom).setLevel(logging.WARNING)
    acces = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SansSucces) for f in acces.filters):
        acces.addFilter(SansSucces())
