"""Durable storage for Assistant conversations (HOS-101).

``ConversationManager`` kept every session in ``self._sessions``, a plain
dict, with a 100-session LRU on top. Two consequences followed, and both
were visible from the UI: restarting the backend erased every transcript,
and the 101st conversation silently deleted the first — permanently, since
nothing else held a copy.

This is the same gap ``UnifiedMemory`` had before HOS-098, and it gets the
same remedy: a durable backend under the existing facade, in the SQLite
file every other table already lives in, rather than a parallel store the
rest of the system would have to learn about.

Two design points are worth stating, because they are what make this cheap
enough to run on every turn:

*Messages are appended, never rewritten.* ``sync`` asks how many rows a
session already has and inserts only what came after. Re-serialising a
whole transcript on each turn would be quadratic over a long conversation,
which is precisely the conversation worth keeping.

*``sync`` is idempotent and self-healing.* It derives the delta from the
database rather than from a counter held in memory, so a call site that
forgets to persist merely defers the write to the next turn instead of
losing the message. Given the choice between an optimisation that can lose
data when someone edits a call site in a year and a ``SELECT COUNT`` that
cannot, this takes the count.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import Integer, String, Text, delete, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.conversation.conversation_models import (
    ConversationContext,
    ConversationSession,
    ConversationStatus,
    Message,
    MessageRole,
)
from backend.memory.db import Base

logger = logging.getLogger("hermes_os.conversation.store")

#: How much of the first user message becomes the session's title. 80 until
#: 2026-12-26: a request that opens on an instruction or a path (« Confie à un
#: sous-agent… : dans /home/… ») was cut before its subject, and no screen
#: could show it. The screens shorten it themselves, on their own width.
TITLE_MAX_CHARS = 200
#: The width of the `title` columns, minus a margin.
_TITRE_CHOISI_MAX = 250


class ConversationRow(Base):
    """One Assistant conversation, minus its messages."""

    __tablename__ = "conversation_session"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), default="anonymous", index=True)
    status: Mapped[str] = mapped_column(String(32), default="active")
    #: Derived from the first user message. Stored rather than computed on
    #: read so listing conversations never has to load their transcripts.
    title: Mapped[str] = mapped_column(String(256), default="")
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[str] = mapped_column(String(40), default="")
    updated_at: Mapped[str] = mapped_column(String(40), default="", index=True)
    #: Le titre choisi par l'opérateur (2026-10-14), à côté de `title`, le
    #: titre dérivé : `sync` réécrit `title` à chaque tour, et un renommage
    #: rangé au même endroit disparaissait au tour suivant. `sync` ne touche
    #: jamais aux colonnes ci-dessous.
    title_custom: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    archived_at: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    pinned_at: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    #: Le projet lié, recopié du contexte à chaque `sync` : filtrer la liste
    #: par projet sans charger chaque contexte JSON.
    project_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)


class ConversationMessageRow(Base):
    """One line of one transcript.

    ``seq`` is the message's position in its conversation, assigned by the
    writer rather than by the database. Ordering by timestamp would be
    wrong: a user message and the reply it triggered can share a
    millisecond, and ISO strings from different clock readings do not break
    that tie in any meaningful way.
    """

    __tablename__ = "conversation_message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(16), default="user")
    content: Mapped[str] = mapped_column(Text, default="")
    timestamp: Mapped[str] = mapped_column(String(40), default="")
    agent_id: Mapped[str] = mapped_column(String(64), default="")
    mission_id: Mapped[str] = mapped_column(String(64), default="")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")


def _loads(raw: str | None, fallback: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except (ValueError, TypeError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _titre_de(contenu: str) -> str:
    from backend.memory.extraction_faits import parole

    dit = parole(contenu)
    if not dit or dit.startswith("```"):  # une photo ou un document envoyé seul porte son nom, pas la consigne écrite pour le modèle (2026-12-28)
        import re

        noms = re.findall(r"^\[Document joint : ([^\]\n]+)|^```[\w+-]*\n// (.+)$|^- `(?:[^`\n]*[\\/])?([^`\n\\/]+)` \(", contenu, re.M)
        dit = ", ".join(next(n for n in trouves if n).strip() for trouves in noms[:3]) or dit
    text = " ".join((dit or contenu).split())
    return text if len(text) <= TITLE_MAX_CHARS else text[: TITLE_MAX_CHARS - 1] + "…"


def derive_title(messages: list[Message]) -> str:
    """The first thing the user actually asked, trimmed to fit a list.

    Falls back to empty rather than to a placeholder like "New conversation":
    an empty title lets the caller decide what to show, whereas a baked-in
    English placeholder would leak into a French UI.
    """
    for message in messages:
        if message.role != MessageRole.USER:
            continue
        titre = _titre_de(message.content or "")
        if titre:
            return titre
    return ""


class SqliteConversationStore:
    """Conversations in the project's existing SQLite database."""

    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.core.config import get_settings
            from backend.memory.db import init_db, make_engine, make_session_factory

            engine = make_engine(get_settings().sqlite_path)
            init_db(engine)
            session_factory = make_session_factory(engine)
        self._session_factory = session_factory
        # SQLite serialises writers; the lock keeps sync's count-then-insert
        # sequence atomic rather than hoping two turns never overlap.
        self._lock = threading.RLock()

    # ── writes ──────────────────────────────────────────────────────────

    def sync(self, session: ConversationSession) -> int:
        """Persist the session and any messages not yet stored.

        Returns the number of messages written, so a caller (or a test) can
        assert on what happened instead of inferring it.
        """
        with self._lock, self._session_factory() as db:
            row = db.get(ConversationRow, session.session_id)
            if row is None:
                row = ConversationRow(session_id=session.session_id)
                db.add(row)
            row.user_id = session.user_id
            row.status = getattr(session.status, "value", str(session.status))
            row.title = derive_title(session.messages)
            row.context_json = json.dumps(vars(session.context), default=str)
            row.project_id = getattr(session.context, "active_project_id", None) or None
            row.metadata_json = json.dumps(session.metadata, default=str)
            row.created_at = session.created_at
            row.updated_at = session.updated_at

            stored = int(db.execute(
                select(func.count()).select_from(ConversationMessageRow).where(
                    ConversationMessageRow.session_id == session.session_id)
            ).scalar() or 0)

            written = 0
            for index in range(stored, len(session.messages)):
                message = session.messages[index]
                db.add(ConversationMessageRow(
                    session_id=session.session_id,
                    seq=index,
                    role=getattr(message.role, "value", str(message.role)),
                    content=message.content or "",
                    timestamp=message.timestamp,
                    agent_id=message.agent_id or "",
                    mission_id=message.mission_id or "",
                    metadata_json=json.dumps(message.metadata or {}, default=str),
                ))
                written += 1

            db.commit()
            return written

    def annoter(self, session_id: str, *, titre: Any = ..., archive: Optional[bool] = None,
                epingle: Optional[bool] = None) -> Optional[dict[str, Any]]:
        """Renommer, archiver, épingler. `titre=None` rend le titre dérivé ;
        `...` n'y touche pas. Rend la ligne listée, ou None si inconnue."""
        from datetime import UTC, datetime

        maintenant = datetime.now(UTC).isoformat()
        with self._lock, self._session_factory() as db:
            row = db.get(ConversationRow, session_id)
            if row is None:
                return None
            if titre is not ...:
                propre = " ".join(str(titre or "").split())[:_TITRE_CHOISI_MAX]
                row.title_custom = propre or None
            if archive is not None:
                row.archived_at = maintenant if archive else None
            if epingle is not None:
                row.pinned_at = maintenant if epingle else None
            db.commit()
        return next((r for r in self.list_recent(limit=1, ids=[session_id], archivees=None)), None)

    def delete(self, session_id: str) -> bool:
        with self._lock, self._session_factory() as db:
            row = db.get(ConversationRow, session_id)
            db.execute(delete(ConversationMessageRow).where(
                ConversationMessageRow.session_id == session_id))
            if row is not None:
                db.delete(row)
            db.commit()
            return row is not None

    def purger_vides(self, plus_vieilles_que_h: float = 24.0) -> int:
        """Efface les conversations ouvertes et jamais écrites. Une ligne nommée ou épinglée par l'opérateur reste."""
        limite = (datetime.now(timezone.utc) - timedelta(hours=plus_vieilles_que_h)).isoformat()
        with self._lock, self._session_factory() as db:
            ecrites = select(ConversationMessageRow.session_id).distinct()
            r = db.execute(delete(ConversationRow).where(
                ConversationRow.session_id.not_in(ecrites), ConversationRow.updated_at < limite,
                ConversationRow.title_custom.is_(None) | (ConversationRow.title_custom == ""),
                ConversationRow.pinned_at.is_(None)))
            db.commit()
            return int(r.rowcount or 0)

    # ── reads ───────────────────────────────────────────────────────────

    def load(self, session_id: str) -> Optional[ConversationSession]:
        with self._session_factory() as db:
            row = db.get(ConversationRow, session_id)
            if row is None:
                return None
            message_rows = list(db.execute(
                select(ConversationMessageRow)
                .where(ConversationMessageRow.session_id == session_id)
                .order_by(ConversationMessageRow.seq)
            ).scalars())

        context = ConversationContext()
        for key, value in _loads(row.context_json, {}).items():
            if hasattr(context, key):
                setattr(context, key, value)

        try:
            status = ConversationStatus(row.status)
        except ValueError:
            status = ConversationStatus.ACTIVE

        return ConversationSession(
            session_id=row.session_id,
            user_id=row.user_id or "anonymous",
            status=status,
            messages=[
                Message(
                    role=_role(m.role),
                    content=m.content or "",
                    timestamp=m.timestamp or "",
                    metadata=_loads(m.metadata_json, {}),
                    agent_id=m.agent_id or "",
                    mission_id=m.mission_id or "",
                )
                for m in message_rows
            ],
            context=context,
            created_at=row.created_at or "",
            updated_at=row.updated_at or "",
            metadata=_loads(row.metadata_json, {}),
        )

    def list_recent(self, limit: int = 20, user_id: str | None = None, *,
                    archivees: Optional[bool] = False, recherche: str = "",
                    project_id: Optional[str] = None,
                    ids: Optional[list[str]] = None,
                    vides: bool = False) -> list[dict[str, Any]]:
        """Most recently active conversations, newest first — épinglées en
        tête.

        Message counts come from a grouped count rather than from loading
        each transcript: the sidebar asks for this on every render, and it
        has no use for the content.

        `archivees` : False = actives seulement, True = archivées seulement,
        None = toutes. `recherche` porte sur les titres (dérivé et choisi)
        et sur le contenu des messages ; `extrait` dit où le contenu a
        trouvé, pour qu'un résultat ne paraisse pas tombé du ciel.

        `vides` : une session est persistée dès son ouverture, avant tout
        message — chaque navigateur neuf et chaque « Nouvelle conversation »
        en créait une. Le 2026-10-14, 187 des 301 conversations en base
        n'avaient aucun message et noyaient la barre sous « Conversation sans
        message ». Elles ne sont pas listées, sauf demande explicite ou
        recherche par identifiants.
        """
        stmt = select(ConversationRow)
        if not vides and ids is None:
            stmt = stmt.where(ConversationRow.session_id.in_(
                select(ConversationMessageRow.session_id)))
        if user_id:
            stmt = stmt.where(ConversationRow.user_id == user_id)
        if ids is not None:
            stmt = stmt.where(ConversationRow.session_id.in_(ids))
        if archivees is True:
            stmt = stmt.where(ConversationRow.archived_at.is_not(None))
        elif archivees is False:
            stmt = stmt.where(ConversationRow.archived_at.is_(None))
        if project_id:
            stmt = stmt.where(ConversationRow.project_id == project_id)
        motif = ""
        if recherche.strip():
            echappe = recherche.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            motif = f"%{echappe}%"
            dans_contenu = select(ConversationMessageRow.session_id).where(
                ConversationMessageRow.content.ilike(motif, escape="\\"))
            stmt = stmt.where(or_(ConversationRow.title.ilike(motif, escape="\\"),
                                  ConversationRow.title_custom.ilike(motif, escape="\\"),
                                  ConversationRow.session_id.in_(dans_contenu)))
        stmt = stmt.order_by(ConversationRow.pinned_at.is_(None), ConversationRow.updated_at.desc()).limit(limit)

        with self._session_factory() as db:
            rows = list(db.execute(stmt).scalars())
            sids = [r.session_id for r in rows]
            counts = dict(db.execute(
                select(ConversationMessageRow.session_id, func.count())
                .where(ConversationMessageRow.session_id.in_(sids))
                .group_by(ConversationMessageRow.session_id)
            ).all()) if sids else {}
            # Les titres d'avant le 2026-12-26 ont été coupés à 80 : leur suite se relit dans le premier message.
            coupes = [r.session_id for r in rows if not r.title_custom and (r.title or "").endswith("…") and len(r.title) <= 80]
            entiers: dict[str, str] = {}
            if coupes:
                for sid, debut in db.execute(
                        select(ConversationMessageRow.session_id, func.substr(ConversationMessageRow.content, 1, 4 * TITLE_MAX_CHARS))
                        .where(ConversationMessageRow.session_id.in_(coupes), ConversationMessageRow.role == MessageRole.USER.value)
                        .order_by(ConversationMessageRow.seq)).all():
                    entiers.setdefault(sid, _titre_de(debut or ""))
            extraits: dict[str, str] = {}
            if motif and sids:
                for sid, contenu in db.execute(
                        select(ConversationMessageRow.session_id, ConversationMessageRow.content)
                        .where(ConversationMessageRow.session_id.in_(sids),
                               ConversationMessageRow.content.ilike(motif, escape="\\"))
                        .order_by(ConversationMessageRow.seq)).all():
                    if sid not in extraits:
                        extraits[sid] = _extrait(contenu or "", recherche.strip())

        return [
            {
                "session_id": r.session_id,
                "user_id": r.user_id or "anonymous",
                "status": r.status,
                "title": r.title_custom or entiers.get(r.session_id) or r.title or "",
                "title_auto": entiers.get(r.session_id) or r.title or "",
                "title_custom": r.title_custom,
                "pinned": r.pinned_at is not None,
                "archived": r.archived_at is not None,
                "project_id": r.project_id,
                "message_count": int(counts.get(r.session_id, 0)),
                "created_at": r.created_at or "",
                "updated_at": r.updated_at or "",
                "branche_de": _loads(r.metadata_json, {}).get("branche_de") or None,
                **({"extrait": extraits[r.session_id]} if r.session_id in extraits else {}),
            }
            for r in rows
        ]

    def count(self) -> int:
        with self._session_factory() as db:
            return int(db.execute(
                select(func.count()).select_from(ConversationRow)).scalar() or 0)


def _extrait(contenu: str, terme: str, marge: int = 60) -> str:
    """Le passage où la recherche a trouvé, sur une ligne."""
    plat = " ".join(contenu.split())
    i = plat.lower().find(terme.lower())
    if i < 0:
        return plat[: marge * 2]
    debut, fin = max(0, i - marge), min(len(plat), i + len(terme) + marge)
    return ("…" if debut else "") + plat[debut:fin] + ("…" if fin < len(plat) else "")


def _role(value: str) -> MessageRole:
    try:
        return MessageRole(value)
    except ValueError:
        return MessageRole.SYSTEM
