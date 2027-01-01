"""L'avis de l'opérateur sur une réponse de l'Assistant (§9.3 Lot D, item 20).

La donnée brute qui manquait à tout apprentissage des réglages : jusqu'ici,
rien ne disait qu'une réponse était bonne ou mauvaise **selon l'opérateur**.
Les bancs mesurent les modèles sur des tâches choisies ; l'avis mesure ce
que l'opérateur a réellement reçu, rapporté à ce qui l'a produit.

Ce que ce module ne fait pas : il ne juge pas. Pas de modèle juge à la
place de l'humain (OpenJarvis en a un, `feedback/judge.py` ; il note sans
que personne ne l'ait demandé, et un juge de 2 Md qui note un 27B mesure
surtout le juge). Il ne touche à aucun réglage non plus : les agrégats
sont lus par qui veut proposer un changement, et ce changement passe par
l'approbation (item 21).

## Rapporté à ce qui a produit la réponse

Modèle, rôle, type de tâche et moteur (`hermes-agent-acp` ou `direct`)
sont **recopiés** dans l'avis au moment du vote, depuis les métadonnées
que le tour a lui-même enregistrées. Recopiés plutôt que joints : une
conversation supprimée emporterait sinon la raison même de l'avis.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.memory.db import Base


class AvisReponse(Base):
    __tablename__ = "avis_reponse"
    __table_args__ = (UniqueConstraint("session_id", "message_index"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    message_index: Mapped[int] = mapped_column(Integer)
    #: +1 ou -1. Pas d'échelle : un pouce se donne en une seconde, une note
    #: sur cinq se réfléchit — et un avis qu'on hésite à donner ne se donne pas.
    note: Mapped[int] = mapped_column(Integer)
    commentaire: Mapped[str] = mapped_column(Text, default="")
    modele: Mapped[str] = mapped_column(String, default="", index=True)
    role: Mapped[str] = mapped_column(String, default="")
    type_tache: Mapped[str] = mapped_column(String, default="", index=True)
    moteur: Mapped[str] = mapped_column(String, default="", index=True)
    cree_le: Mapped[datetime] = mapped_column(DateTime)


class AvisRefuse(ValueError):
    """Un avis qui ne porte sur aucune réponse réelle."""


def enregistrer(session: Session, *, session_id: str, message_index: int, note: int,
                commentaire: str, message: Any) -> AvisReponse:
    """Écrire (ou remplacer) l'avis sur la réponse `message`.

    `message` est le message tel que la conversation l'a enregistré —
    l'appelant le relit, il ne le reçoit pas du client : un avis sur une
    position qui n'est pas une réponse de Hermes est refusé, pas deviné.
    """
    if note not in (1, -1):
        raise AvisRefuse("note attendue : 1 (utile) ou -1 (pas utile)")
    role_message = getattr(getattr(message, "role", None), "value", getattr(message, "role", ""))
    if message is None or str(role_message) != "hermes":
        raise AvisRefuse(f"aucune réponse de Hermes à la position {message_index}")
    meta = dict(getattr(message, "metadata", None) or {})
    existant = session.execute(select(AvisReponse).where(
        AvisReponse.session_id == session_id,
        AvisReponse.message_index == message_index)).scalar_one_or_none()
    avis = existant or AvisReponse(id=str(uuid.uuid4()), session_id=session_id,
                                   message_index=message_index)
    avis.note = note
    avis.commentaire = (commentaire or "").strip()[:2000]
    avis.modele = str(meta.get("model") or "")
    avis.role = str(meta.get("role") or "")
    avis.type_tache = str(meta.get("task_type") or "")
    # Avant ce lot, le chemin direct n'inscrivait pas son moteur : une
    # réponse sans `runtime` vient donc de lui.
    avis.moteur = str(meta.get("runtime") or "direct")
    avis.cree_le = datetime.now(UTC)
    if existant is None:
        session.add(avis)
    session.commit()
    session.refresh(avis)
    return avis


def agreger(session: Session) -> list[dict]:
    """Par modèle, moteur et type de tâche : combien d'avis, combien
    d'utiles. Le taux n'est rendu qu'à partir de cinq avis — en dessous,
    « 100 % » sur un seul pouce se lirait comme une mesure."""
    groupes: dict[tuple[str, str, str], dict] = {}
    for a in session.execute(select(AvisReponse)).scalars():
        cle = (a.modele, a.moteur, a.type_tache)
        g = groupes.setdefault(cle, {"modele": a.modele, "moteur": a.moteur,
                                     "type_tache": a.type_tache, "avis": 0, "utiles": 0})
        g["avis"] += 1
        g["utiles"] += 1 if a.note > 0 else 0
    sortie = []
    for g in groupes.values():
        g["taux_utile"] = round(g["utiles"] / g["avis"], 3) if g["avis"] >= 5 else None
        sortie.append(g)
    return sorted(sortie, key=lambda g: (-g["avis"], g["modele"]))


@contextmanager
def ouvrir() -> Iterator[Session]:
    """Même base que l'audit et les conversations, table garantie — le
    schéma est posé par `init_db`, idempotent (même raison que
    `audit_log.open_session`)."""
    from backend.core.config import get_settings
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(get_settings().sqlite_path)
    init_db(engine)
    with make_session_factory(engine)() as session:
        yield session


def lire(session: Session, session_id: str) -> dict[int, int]:
    """Les avis déjà donnés dans une conversation, par position."""
    return {a.message_index: a.note for a in session.execute(
        select(AvisReponse).where(AvisReponse.session_id == session_id)).scalars()}
