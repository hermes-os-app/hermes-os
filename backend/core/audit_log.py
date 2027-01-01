"""Structured audit log — cahier des charges §18.

Every important action produces one record with the exact shape §18
specifies: who acted, what was asked, which model the router picked and
why, what was touched, and what it cost (duration, tokens, tokens/s,
VRAM). Stored twice, as the spec asks: a queryable `audit_log` table and
a JSON file under `data/logs/`.

**Why the metrics matter beyond bookkeeping.** §22.1 sets latency targets
and §28's T1/T3/T5 test them — but nothing in this codebase measured a
duration or a token rate, so those criteria were not failing, they were
*unverifiable*. `Timer` below is what makes them measurable.

**Redaction happens on write, never on read.** A secret that reached the
disk has already leaked; filtering it at display time would be theatre.
§18 says "aucun secret ne doit apparaître dans les logs", so the record
is scrubbed before it is stored, in both destinations.

**Recording is an explicit call.** No decorator on respond(), no hidden
hook. That is the rule this project applies to every cross-cutting effect
(see self_evolution/pipeline.py and agents/aegis.py for the same
reasoning): a caller that did not ask to be logged is not logged, and a
reader can see where records come from.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.core.config import get_settings
from backend.memory.db import Base

# Patterns scrubbed before anything is written. Deliberately conservative:
# each targets a shape that is *only* ever a credential, so a false
# positive costs a redacted log line, never a leaked one. The value is
# replaced rather than the whole line — the surrounding context is what
# makes a log useful.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Bearer FIRST, and it must run before the key=value rule below.
    # Otherwise "Authorization: Bearer <token>" matches that rule with
    # "Bearer" as the *value*, redacting the word and leaving the token
    # in the log — a leak that looks like a redaction, which is worse
    # than no redaction at all. Found by the tests, not by review.
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer [REDACTED]"),
    # key=value / "key": "value" for anything *named* like a credential.
    # The leading [\w-]* matters: \b does not fire between "_" and "T",
    # so TELEGRAM_BOT_TOKEN would not have matched a bare \btoken.
    (re.compile(
        r'(?i)\b[\w-]*?(api[_-]?key|secret|token|password|passwd|authorization'
        r'|access[_-]?key|private[_-]?key|client[_-]?secret)'
        r'(\s*[:=]\s*)(["\']?)([^\s"\',;}]{4,})',
    ), r"\g<0>"),  # replaced by _redact_keyed below, which keeps the key
    # Common provider key shapes, matched on their own.
    #
    # A-10 (HOS-290): the class after "sk-" excludes "-", so the rule
    # below used to be `\bsk-[A-Za-z0-9]{16,}\b` and could not match
    # `sk-or-v1-<64 hex>` — OpenRouter's own key format, and OpenRouter
    # is the provider this repo actually calls. Measured before the fix:
    # `sk-<32 alnum>` refused, all eight `sk-or-v1-…` placements allowed
    # straight through the firewall.
    #
    # The optional `{0,3}` segments are the provider labels that live
    # between the scheme and the entropy (`or-v1-`, and `ant-`/`proj-`
    # for other vendors). They are bounded rather than open so that the
    # rule stays a key shape and not "anything containing sk-": each
    # label is at most 8 lowercase-alnum chars, and the final run still
    # carries the original 16-char entropy floor. That floor is what
    # keeps prose out — "le préfixe sk-or", "le format est sk-or-v1-<hex>"
    # and "risk-reward" all fail it, verified.
    (re.compile(r"\bsk-(?:[a-z0-9]{1,8}-){0,3}[A-Za-z0-9]{16,}\b"),
     "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"), "[REDACTED]"),
    # Telegram bot tokens: <digits>:<base64-ish>. The suffix is normally
    # 35 chars; the threshold is 20 so a shortened or test token is
    # scrubbed too — under-matching here costs a leak.
    (re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b"), "[REDACTED]"),
    # §9.3 Lot C item 17 : quatre formes qu'un fichier de travail porte
    # couramment et qu'aucune règle ci-dessus ne voyait. Mesuré avant ce
    # changement, une sortie d'outil contenant chacune ressortait intacte
    # du masquage : clé AWS (`AKIA…`/`ASIA…`), clé Anthropic
    # (`sk-ant-api03-…`, dont l'entropie contient `-` et `_`, ce que la
    # règle `sk-` ci-dessus exige d'éviter pour ne pas avaler la prose),
    # jeton Slack (`xox?-…`), et un bloc PEM de clé privée.
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED]"),
    (re.compile(r"\bsk-ant-[a-z]{2,8}\d{0,3}-[A-Za-z0-9_-]{20,}"), "[REDACTED]"),
    (re.compile(r"\bxox[abposr]-[0-9A-Za-z-]{10,}"), "[REDACTED]"),
    # Le bloc entier, en-tête compris : un corps base64 sans son en-tête
    # ne se reconnaît plus. La seconde branche couvre la clé **tronquée**
    # — une sortie d'outil coupée à 4000 caractères perd souvent son
    # `-----END`, et une règle qui l'exigerait laisserait passer tout le
    # corps. Elle ne consomme que des lignes base64 d'au moins 16
    # caractères, pour ne pas avaler la prose qui suivrait l'en-tête.
    (re.compile(
        r"-----BEGIN ((?:[A-Z0-9]+ )*)PRIVATE KEY-----"
        r"(?:[\s\S]*?-----END \1PRIVATE KEY-----"
        r"|(?:\s*[A-Za-z0-9+/=]{16,})*)"),
     "[REDACTED]"),
)

# The keyed rule needs a function, not a template: it must keep the key
# and the separator while replacing only the value.
_KEYED_PATTERN = _SECRET_PATTERNS[1][0]


def _redact_keyed(match: re.Match[str]) -> str:
    whole = match.group(0)
    value = match.group(4)
    return whole[: len(whole) - len(value)] + REDACTED

REDACTED = "[REDACTED]"


def redact(value: Any) -> Any:
    """Scrub secrets from a string, or recursively from a structure.

    Also used by callers that want to sanitise something before it goes
    anywhere else — this is the closest thing the project has to §17.1's
    `secret_scanner`, and reusing it beats a second, divergent copy.

    §9.3 Lot C item 17 : c'est aussi le masquage des sorties d'outils
    **affichées** (chat NDJSON, `/ws`, événements runtime, rapports de
    mission). Ce n'est pas le « filtrage à l'affichage » que la docstring
    du module refuse pour le journal : là, le secret n'aurait jamais dû
    atteindre le disque ; ici, il y est légitimement — dans le fichier de
    travail que l'agent lit — et c'est sa copie vers un navigateur,
    éventuellement partagé par tunnel, qu'on retient. Les appelants
    masquent la copie émise, jamais la donnée que l'agent reçoit.
    """
    if isinstance(value, str):
        scrubbed = value
        for pattern, replacement in _SECRET_PATTERNS:
            if pattern is _KEYED_PATTERN:
                scrubbed = pattern.sub(_redact_keyed, scrubbed)
            else:
                scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class AuditRecord(Base):
    """§18's record. Scalar fields are columns so they can be filtered in
    SQL; the nested blocks stay JSON text, because their shape belongs to
    the spec rather than to this table."""

    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    session_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    agent: Mapped[str] = mapped_column(String, index=True)
    request: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[str] = mapped_column(String, index=True, default="success")

    routing_decision: Mapped[str] = mapped_column(Text, default="null")  # JSON
    context_used: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    steps_executed: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    files_modified: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    tests_run: Mapped[str] = mapped_column(Text, default="null")  # JSON dict | null

    validation_requested: Mapped[bool] = mapped_column(default=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Split out from duration on purpose: §22.1 budgets time-to-first-token
    # separately from throughput, because a slow *load* and a slow *model*
    # need opposite fixes and a single total cannot tell them apart.
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_thinking_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_per_second: Mapped[float | None] = mapped_column(Float, nullable=True)
    vram_used_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


@dataclass
class AuditEntry:
    """What a caller fills in. Everything optional except the agent —
    a record that cannot say who acted is not worth keeping."""

    agent: str
    request: str = ""
    result: str = "success"
    session_id: str | None = None
    task_id: str | None = None
    project_id: str | None = None
    routing_decision: dict | None = None
    context_used: list[str] = field(default_factory=list)
    steps_executed: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    tests_run: dict | None = None
    validation_requested: bool = False
    duration_ms: int | None = None
    first_token_ms: int | None = None
    first_thinking_ms: int | None = None
    tokens_used: int | None = None
    tokens_per_second: float | None = None
    vram_used_gb: float | None = None
    error: str | None = None


# Stored as JSON text: their shape belongs to §18, not to this table.
_JSON_FIELDS = frozenset({
    "routing_decision", "context_used", "steps_executed", "files_modified", "tests_run",
})


def _logs_dir() -> Path:
    directory = Path(get_settings().logs_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def to_dict(record: AuditRecord) -> dict:
    """§18's JSON shape, exactly."""
    return {
        "id": record.id,
        "timestamp": record.timestamp.isoformat(),
        "session_id": record.session_id,
        "task_id": record.task_id,
        "project_id": record.project_id,
        "agent": record.agent,
        "request": record.request,
        "routing_decision": json.loads(record.routing_decision),
        "context_used": json.loads(record.context_used),
        "steps_executed": json.loads(record.steps_executed),
        "files_modified": json.loads(record.files_modified),
        "tests_run": json.loads(record.tests_run),
        "validation_requested": record.validation_requested,
        "duration_ms": record.duration_ms,
        "first_token_ms": record.first_token_ms,
        "first_thinking_ms": record.first_thinking_ms,
        "tokens_used": record.tokens_used,
        "tokens_per_second": record.tokens_per_second,
        "vram_used_gb": record.vram_used_gb,
        "result": record.result,
        "error": record.error,
    }


def record(session: Session, entry: AuditEntry) -> AuditRecord:
    """Write one audit record — scrubbed, to both destinations.

    The JSON file is written after the commit and its failure is
    swallowed: losing a log line is bad, but failing the *action* that was
    being logged because the disk is full would be worse.
    """
    clean = {k: redact(v) for k, v in asdict(entry).items()}

    # Derived from the dataclass rather than listed by hand. The hand-written
    # version omitted first_token_ms when that field was added: it persisted
    # as null, read back as null, and nothing failed — the field looked
    # recorded while measuring nothing. Building the row from asdict() makes
    # the next added field persist by default instead of by remembering.
    row = AuditRecord(
        id=str(uuid.uuid4()),
        timestamp=datetime.now(UTC),
        **{
            key: json.dumps(value) if key in _JSON_FIELDS else value
            for key, value in clean.items()
        },
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    try:
        day = row.timestamp.strftime("%Y-%m-%d")
        with (_logs_dir() / f"{day}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(to_dict(row), ensure_ascii=False) + "\n")
    except OSError:
        pass

    return row



@contextmanager
def open_session() -> Iterator[Session]:
    """A session with the audit table guaranteed to exist.

    Callers used to build their own engine and rely on some *other*
    component (Kronos, Echo, Aegis) having called init_db first. On a
    fresh install where /chat is the first thing touched, that had not
    happened, so the write failed with "no such table" — and since
    record() swallows its own errors on purpose, it failed silently and
    permanently. init_db is idempotent, so owning it here costs nothing
    and removes the hidden ordering dependency.
    """
    from backend.core.config import get_settings
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(get_settings().sqlite_path)
    init_db(engine)
    with make_session_factory(engine)() as session:
        yield session


def list_records(
    session: Session,
    *,
    session_id: str | None = None,
    agent: str | None = None,
    result: str | None = None,
    limit: int = 100,
) -> list[AuditRecord]:
    stmt = select(AuditRecord).order_by(AuditRecord.timestamp.desc())
    if session_id:
        stmt = stmt.where(AuditRecord.session_id == session_id)
    if agent:
        stmt = stmt.where(AuditRecord.agent == agent)
    if result:
        stmt = stmt.where(AuditRecord.result == result)
    return list(session.execute(stmt.limit(max(1, min(limit, 1000)))).scalars())


def jetons_de_reponse_par_modele(session: Session) -> dict[str, int]:
    """Les `tokens_used` de tout l'audit, par modèle retenu au routage —
    sans le plafond de `list_records` : un total d'économies (§9.3 A-5)
    qui tronquerait l'histoire à 1000 entrées se tromperait sans le dire.
    Par modèle, parce qu'un tour servi par le cloud n'est pas une
    économie : c'est à l'appelant de trier."""
    totaux: dict[str, int] = {}
    for jetons, decision in session.execute(
            select(AuditRecord.tokens_used, AuditRecord.routing_decision)):
        try:
            d = json.loads(decision or "null")
        except ValueError:
            d = None
        modele = str((d or {}).get("model_selected") or "") if isinstance(d, dict) else ""
        totaux[modele] = totaux.get(modele, 0) + int(jetons or 0)
    return totaux



class Timer:
    """Mesure un tour : durée, premier contenu, premier raisonnement.

    Ne compte **pas** de jetons. Jusqu'au 2026-10-14, `tokens` comptait les
    fragments `content` du flux et `tokens_per_second` les divisait par la
    durée — un fragment n'est pas un jeton : son découpage dépend du
    transport et du runtime, et le chiffre finissait au journal d'audit et
    dans `/logs/latency` sous le nom de débit. Les jetons viennent du
    runtime (`usage`, `timings`) via `backend/conversation/metriques_tour`.
    `fragments_contenu` reste, sous son nom : il dit seulement si du
    contenu est arrivé.
    """

    def __init__(self) -> None:
        self._start = time.monotonic()
        self._first_token_at: float | None = None
        self._first_thinking_at: float | None = None
        self.fragments_contenu = 0

    async def measure(self, stream):
        """Pass a text stream through, timing its first fragment."""
        async for fragment in stream:
            if self._first_token_at is None:
                self._first_token_at = time.monotonic()
            self.fragments_contenu += 1
            yield fragment

    async def measure_events(self, stream):
        """Same, for a stream of tagged chunks. Seul le contenu compte comme
        « premier contenu » ; le raisonnement est daté à part."""
        async for chunk in stream:
            now = time.monotonic()
            if chunk.kind == "thinking":
                if self._first_thinking_at is None:
                    self._first_thinking_at = now
            elif chunk.kind == "content":
                # Seul le contenu (corrigé le 2026-10-08) : appels d'outils,
                # commandes et annonces d'accord passaient pour du contenu,
                # et un tour sans un mot de réponse ne se disait plus « empty ».
                if self._first_token_at is None:
                    self._first_token_at = now
                self.fragments_contenu += 1
            yield chunk

    @property
    def duration_ms(self) -> int:
        return int((time.monotonic() - self._start) * 1000)

    @property
    def first_token_ms(self) -> int | None:
        """What §22.1 actually budgets — the targets are on the *first*
        content, not on the whole answer."""
        if self._first_token_at is None:
            return None
        return int((self._first_token_at - self._start) * 1000)

    @property
    def first_thinking_ms(self) -> int | None:
        """When the reasoning phase began streaming. `first_token_ms`
        keeps meaning the first *content* — the two together say whether a
        slow answer was thinking or merely late."""
        if self._first_thinking_at is None:
            return None
        return int((self._first_thinking_at - self._start) * 1000)
