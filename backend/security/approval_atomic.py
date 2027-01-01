"""Atomic approval consumption shared by Aegis and ACP.

The historical queue used a SELECT followed by a Python-side status change.
Two concurrent workers could both observe the same approved row before either
committed and therefore both spend one human approval. The helper below makes
consumption a compare-and-set UPDATE in the database.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.security import approvals
from backend.security.empreinte import couvre


def _now_naive() -> datetime:
    """Use the queue's clock so tests and runtime share one time source."""
    return approvals._now().astimezone(UTC).replace(tzinfo=None)


def _live(entry: approvals.PendingApproval, now: datetime) -> bool:
    expires = entry.expires_at
    if expires is None:
        return entry.usages_restants is None or entry.usages_restants > 0
    if expires.tzinfo is None:
        return expires > now
    return expires.astimezone(UTC).replace(tzinfo=None) > now


def _spend(session: Session, entry: approvals.PendingApproval) -> approvals.PendingApproval | None:
    now = _now_naive()
    not_expired = (
        approvals.PendingApproval.expires_at.is_(None)
        | (approvals.PendingApproval.expires_at > now)
    )
    base = (
        approvals.PendingApproval.id == entry.id,
        approvals.PendingApproval.status == approvals.ApprovalStatus.APPROVED,
        not_expired,
    )

    if entry.usages_restants is None:
        result = session.execute(
            update(approvals.PendingApproval)
            .where(*base)
            .values(status=approvals.ApprovalStatus.USED)
        )
    elif entry.usages_restants > 1:
        result = session.execute(
            update(approvals.PendingApproval)
            .where(*base, approvals.PendingApproval.usages_restants == entry.usages_restants)
            .values(usages_restants=approvals.PendingApproval.usages_restants - 1)
        )
    elif entry.usages_restants == 1:
        result = session.execute(
            update(approvals.PendingApproval)
            .where(*base, approvals.PendingApproval.usages_restants == 1)
            .values(usages_restants=0, status=approvals.ApprovalStatus.USED)
        )
    else:
        return None

    if result.rowcount != 1:
        session.rollback()
        return None
    session.commit()
    return session.get(approvals.PendingApproval, entry.id)


def consume_approval(
    session: Session,
    *,
    action_type: str,
    target_path: str | None,
    description: str = "",
    discriminants: dict | None = None,
) -> approvals.PendingApproval | None:
    """Consume one exact approval, then a bounded tree approval.

    The description remains API-compatible but does not influence identity.
    Every successful return means the database state was atomically changed.
    """
    fingerprint = approvals.fingerprint_for(
        action_type, target_path, description, discriminants=discriminants
    )
    now = _now_naive()
    exact = session.execute(
        select(approvals.PendingApproval)
        .where(
            approvals.PendingApproval.fingerprint == fingerprint,
            approvals.PendingApproval.status == approvals.ApprovalStatus.APPROVED,
        )
        .order_by(approvals.PendingApproval.decided_at.desc())
    ).scalars().all()
    for entry in exact:
        if _live(entry, now):
            consumed = _spend(session, entry)
            if consumed is not None:
                return consumed

    if not target_path:
        return None
    scoped = session.execute(
        select(approvals.PendingApproval)
        .where(
            approvals.PendingApproval.action_type == action_type,
            approvals.PendingApproval.portee == approvals.PORTEE_ARBORESCENCE,
            approvals.PendingApproval.status == approvals.ApprovalStatus.APPROVED,
        )
        .order_by(approvals.PendingApproval.decided_at.desc())
    ).scalars().all()
    for entry in scoped:
        if not _live(entry, now) or not entry.portee_racine:
            continue
        if couvre(entry.portee_racine, target_path):
            consumed = _spend(session, entry)
            if consumed is not None:
                return consumed
    return None
