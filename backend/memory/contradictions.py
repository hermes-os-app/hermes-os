"""Contradictions entre souvenirs (refonte Mémoire, étape 2).

Deux souvenirs en vigueur qui s'opposent (« constructeur : 27B » / « constructeur : Tiel »)
sont consignés ici, jamais résolus seuls : **l'opérateur tranche**. Trancher périme le
perdant (`obsolete`, date de fin de validité, `remplace_par` vers le gagnant) sans rien
supprimer, à la façon des faits datés de Graphiti : le passé reste lisible, l'agent ne le
lit plus. Le détecteur (modèle local, au repos, sous bail) n'écrit qu'ici : `signaler`.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, Text, or_, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.memory import episodic
from backend.memory.db import Base

OUVERTE, TRANCHEE, ECARTEE = "ouverte", "tranchee", "ecartee"


class Contradiction(Base):
    __tablename__ = "memory_contradictions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    a_id: Mapped[str] = mapped_column(String, index=True)
    b_id: Mapped[str] = mapped_column(String, index=True)
    raison: Mapped[str] = mapped_column(Text, default="")
    #: `modele:<tag>` ou `operateur` : qui a vu l'opposition. Une trace, pas une autorité.
    detectee_par: Mapped[str] = mapped_column(String, default="operateur")
    detectee_le: Mapped[datetime] = mapped_column(DateTime)
    statut: Mapped[str] = mapped_column(String, default=OUVERTE, index=True)
    gagnant_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tranchee_le: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ContradictionInconnue(KeyError):
    pass


class ContradictionInvalide(ValueError):
    pass


def signaler(session: Session, a_id: str, b_id: str, *, raison: str = "",
             par: str = "operateur") -> Contradiction:
    """Consigner une opposition ; la même paire (dans un sens ou l'autre) n'est jamais
    ouverte deux fois, et une paire déjà tranchée ou écartée ne rouvre pas d'elle-même."""
    if a_id == b_id:
        raise ContradictionInvalide("un souvenir ne se contredit pas lui-même")
    for i in (a_id, b_id):
        if episodic.get_memory(session, i) is None:
            raise ContradictionInvalide(f"souvenir inconnu : {i}")
    existante = session.scalars(select(Contradiction).where(
        or_((Contradiction.a_id == a_id) & (Contradiction.b_id == b_id),
            (Contradiction.a_id == b_id) & (Contradiction.b_id == a_id)))).first()
    if existante is not None:
        return existante
    c = Contradiction(id=uuid.uuid4().hex, a_id=a_id, b_id=b_id, raison=raison.strip(),
                      detectee_par=par, detectee_le=datetime.now(UTC), statut=OUVERTE)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c


def ouvertes(session: Session) -> list[Contradiction]:
    return list(session.scalars(select(Contradiction).where(Contradiction.statut == OUVERTE)
                                .order_by(Contradiction.detectee_le.desc())))


def _get(session: Session, cid: str) -> Contradiction:
    c = session.get(Contradiction, cid)
    if c is None:
        raise ContradictionInconnue(cid)
    return c


def trancher(session: Session, cid: str, garder_id: str) -> Contradiction:
    """Garder `garder_id` : l'autre souvenir est périmé (daté, restaurable), pas supprimé."""
    c = _get(session, cid)
    if c.statut != OUVERTE:
        raise ContradictionInvalide("déjà traitée")
    if garder_id not in (c.a_id, c.b_id):
        raise ContradictionInvalide("le souvenir gardé doit être l'un des deux")
    perdant_id = c.b_id if garder_id == c.a_id else c.a_id
    perdant = episodic.get_memory(session, perdant_id)
    if perdant is not None:
        perdant.valide_jusqu_a = datetime.now(UTC)
        episodic.changer_etat(session, perdant, "obsolete", remplace_par=garder_id)
    c.statut, c.gagnant_id, c.tranchee_le = TRANCHEE, garder_id, datetime.now(UTC)
    session.commit()
    session.refresh(c)
    return c


def ecarter(session: Session, cid: str) -> Contradiction:
    """« Ce n'est pas une contradiction » : les deux restent en vigueur, la paire ne revient pas."""
    c = _get(session, cid)
    if c.statut != OUVERTE:
        raise ContradictionInvalide("déjà traitée")
    c.statut, c.tranchee_le = ECARTEE, datetime.now(UTC)
    session.commit()
    session.refresh(c)
    return c
