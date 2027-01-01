"""Trace des souvenirs servis à l'agent (refonte Mémoire, étape 3 : « pourquoi s'en souvient-il »).

`episodic.search_pour_agent` est le seul chemin par lequel un souvenir épisodique entre dans le
raisonnement de l'agent ; chaque appel y laisse ici une ligne par souvenir retenu, avec la
requête qui l'a fait remonter et un `appel_id` commun : les souvenirs servis ensemble forment
les faisceaux de la galaxie. `utilise_le` dit *quand* ; cette table dit *pourquoi* et *avec quoi*.
"""
from __future__ import annotations

import logging
import uuid
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.memory.db import Base

logger = logging.getLogger(__name__)


class MemoireServie(Base):
    __tablename__ = "memory_servie"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    appel_id: Mapped[str] = mapped_column(String, index=True)
    memory_id: Mapped[str] = mapped_column(String, index=True)
    requete: Mapped[str] = mapped_column(String)
    rang: Mapped[float] = mapped_column(Float, default=0.0)
    servie_le: Mapped[datetime] = mapped_column(DateTime, index=True)
    #: D'où vient le service : `mcp` (search_pour_agent) ou `chat` (compilateur de contexte).
    canal: Mapped[str] = mapped_column(String, default="mcp")


def enregistrer(session: Session, requete: str, ids: list[str], *, canal: str = "mcp") -> None:
    """Une ligne par souvenir servi. Ne lève jamais : tracer ne doit pas priver l'agent de mémoire,
    mais l'échec est journalisé, pas avalé."""
    if not ids:
        return
    try:
        appel, maintenant = uuid.uuid4().hex, datetime.now(UTC)
        for rang, mid in enumerate(ids):
            session.add(MemoireServie(id=uuid.uuid4().hex, appel_id=appel, memory_id=mid,
                                      requete=requete[:200], rang=float(rang), servie_le=maintenant, canal=canal))
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("trace des souvenirs servis non écrite", exc_info=True)


def pourquoi(session: Session, memory_id: str, *, limite: int = 50) -> dict:
    """Combien de fois, à quelle demande, et avec quels autres souvenirs."""
    lignes = list(session.scalars(select(MemoireServie).where(MemoireServie.memory_id == memory_id)
                                  .order_by(MemoireServie.servie_le.desc()).limit(limite)))
    appels = {ligne.appel_id for ligne in lignes}
    voisins: Counter[str] = Counter()
    if appels:
        for v in session.scalars(select(MemoireServie).where(
                MemoireServie.appel_id.in_(appels), MemoireServie.memory_id != memory_id)):
            voisins[v.memory_id] += 1
    return {
        "servie": len(lignes),
        "derniere": lignes[0].servie_le.isoformat() if lignes else None,
        "requetes": [{"requete": ligne.requete, "le": ligne.servie_le.isoformat()} for ligne in lignes[:10]],
        "avec": [{"id": i, "fois": n} for i, n in voisins.most_common(8)],
    }
