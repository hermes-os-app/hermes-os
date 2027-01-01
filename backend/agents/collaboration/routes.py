"""Routes du moteur de collaboration (HOS-044).

Restent celles qu'un écran appelle (messages, délégation, demande de revue,
historique). Diffusion, non-lus, conversation, liste et suivi des
délégations, verdict de revue et consensus sont partis le 2026-11-13 (dette
d'orphelins) : aucun appelant, ni cockpit, ni script, ni plugin de l'agent.
Le moteur garde ces méthodes ; seule la surface HTTP a disparu.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body

from backend.agents.collaboration.collaboration_engine import CollaborationEngine

router = APIRouter(prefix="/collaboration", tags=["collaboration"])

_engine: Optional[CollaborationEngine] = None


def create_collaboration_routes(engine: CollaborationEngine) -> APIRouter:
    global _engine
    _engine = engine
    return router


def _ensure_engine():
    if _engine is None:
        from fastapi import HTTPException
        raise HTTPException(503, "Collaboration engine not initialized")


# ── Messages ─────────────────────────────────────────────────

@router.get("/messages")
async def get_inbox(agent_id: str = ""):
    _ensure_engine()
    if agent_id:
        messages = _engine.get_inbox(agent_id)
    else:
        messages = []
    return {
        "messages": [
            {
                "message_id": m.message_id,
                "sender_id": m.sender_id,
                "recipient_id": m.recipient_id,
                "type": m.type.value,
                "subject": m.subject,
                "body": m.body,
                "read": m.read,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
        "total": len(messages),
    }


@router.post("/messages")
async def send_message(payload: dict = Body(...)):
    _ensure_engine()
    msg = _engine.send_message(
        sender_id=payload["sender_id"],
        recipient_id=payload["recipient_id"],
        subject=payload.get("subject", ""),
        body=payload.get("body", ""),
        mission_id=payload.get("mission_id", ""),
        node_id=payload.get("node_id", ""),
    )
    return {
        "message_id": msg.message_id,
        "sender_id": msg.sender_id,
        "recipient_id": msg.recipient_id,
        "type": msg.type.value,
    }


# ── Delegation ───────────────────────────────────────────────

@router.post("/delegate")
async def delegate(payload: dict = Body(...)):
    _ensure_engine()
    d = _engine.delegate_task(
        from_id=payload["from_agent_id"],
        to_id=payload["to_agent_id"],
        mission_id=payload.get("mission_id", ""),
        node_id=payload.get("node_id", ""),
        title=payload.get("title", ""),
        description=payload.get("description", ""),
        reason=payload.get("reason", ""),
        required_capabilities=payload.get("required_capabilities"),
    )
    return {
        "delegation_id": d.delegation_id,
        "from": d.from_agent_id,
        "to": d.to_agent_id,
        "status": d.status.value,
    }


# ── Reviews ──────────────────────────────────────────────────

@router.post("/review")
async def request_review(payload: dict = Body(...)):
    _ensure_engine()
    r = _engine.request_review(
        requester_id=payload["requester_id"],
        reviewer_id=payload["reviewer_id"],
        mission_id=payload.get("mission_id", ""),
        node_id=payload.get("node_id", ""),
        title=payload.get("title", ""),
        content=payload.get("content", {}),
        description=payload.get("description", ""),
    )
    return {"review_id": r.review_id, "status": r.status.value}


# ── History ──────────────────────────────────────────────────

@router.get("/history")
async def get_history(mission_id: str = ""):
    _ensure_engine()
    if mission_id:
        return _engine.get_mission_history(mission_id)
    return _engine.stats()
