"""Control-plane commands that target the canonical Hermes Agent session registry."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(tags=["agent-control"])
logger = logging.getLogger("hermes_os.api.agent_control")


def _tracer(topic: str, payload: dict[str, Any]) -> None:
    """Best-effort Hermes OS audit trail; never hides the runtime result."""
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(topic, payload)
    except Exception:  # pragma: no cover - diagnostics must not break control
        logger.debug("unable to trace %s", topic, exc_info=True)


async def _sessions_vivantes() -> list[dict[str, Any]]:
    """Snapshot read-only du registre ACP réellement vivant."""
    from backend.ral.adapters.sessions_de_mission import registre

    return await registre().sessions_actives()


@router.get(
    "/bridge/agent/sessions/live",
    summary="Lister les sessions Hermes Agent actuellement vivantes",
)
async def sessions_vivantes() -> JSONResponse:
    """Exposer uniquement l'état du registre ACP local, pas son contenu privé."""
    try:
        sessions = await _sessions_vivantes()
    except Exception as exc:  # pragma: no cover - defensive runtime boundary
        logger.warning("unable to inspect live agent sessions: %s", exc)
        _tracer(
            "bridge.agent.sessions_live.erreur",
            {"raison": f"{type(exc).__name__}: {exc}"},
        )
        return JSONResponse(
            {
                "disponible": False,
                "erreur": f"{type(exc).__name__}: {exc}",
                "sessions": [],
            },
            status_code=503,
        )

    return JSONResponse(
        {
            "disponible": True,
            "erreur": None,
            "sessions": sessions,
        }
    )


@router.post(
    "/bridge/agent/sessions/{cle}/interrupt",
    summary="Demander l'interruption de la session agent vivante",
)
async def interrompre_session(cle: str) -> JSONResponse:
    """Forward an interrupt to the canonical mission-session registry.

    The registry owns the live ACP session. The route deliberately does not
    create a new registry, infer a project, or pretend that a sent cancel is
    already complete. ``applique`` means only that a live session accepted the
    cancel request; the next execution/event update is authoritative for the
    terminal outcome.
    """
    cle = cle.strip()
    if not cle:
        return JSONResponse(
            {"applique": False, "erreur": "clé de session vide"}, status_code=400
        )

    from backend.ral.adapters.sessions_de_mission import registre

    demande = {"cle": cle}
    _tracer("bridge.agent.interruption.demandee", demande)

    try:
        envoyee = await registre().interrompre(cle)
    except Exception as exc:  # pragma: no cover - defensive runtime boundary
        logger.warning("agent session interruption failed for %s: %s", cle, exc)
        _tracer(
            "bridge.agent.interruption.erreur",
            {**demande, "raison": f"{type(exc).__name__}: {exc}"},
        )
        return JSONResponse(
            {
                "applique": False,
                "erreur": f"{type(exc).__name__}: {exc}",
            },
            status_code=503,
        )

    if not envoyee:
        _tracer(
            "bridge.agent.interruption.absente",
            demande,
        )
        return JSONResponse(
            {
                "applique": False,
                "erreur": "aucune session agent vivante pour cette clé",
            }
        )

    _tracer("bridge.agent.interruption.envoyee", demande)
    return JSONResponse(
        {
            "applique": True,
            "erreur": None,
            "etat": "demande_envoyee",
        }
    )
