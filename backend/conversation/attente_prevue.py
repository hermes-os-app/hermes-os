"""Combien de temps avant le premier mot, d'après les derniers tours du même modèle.

Mesuré le 2026-12-26 sur 63 réponses : 47 s en médiane à la première question d'une conversation, 5,8 s aux suivantes,
et rien à l'écran pour le dire. Une médiane de ce qui s'est passé, jamais un calcul : sans assez de tours, on se tait."""
from __future__ import annotations

import json
import logging
import statistics
from typing import Any

from sqlalchemy import select

logger = logging.getLogger(__name__)

TOURS_MINIMUM = 3
TOURS_LUS = 120
TOURS_GARDES = 15


def _ttft(brut: str | None) -> float | None:
    try:
        mesure = (json.loads(brut or "{}") or {}).get("ttft_s")
    except ValueError:
        return None
    valeur = mesure.get("valeur") if isinstance(mesure, dict) else None
    return float(valeur) if isinstance(valeur, (int, float)) else None


def attente_prevue(session: Any, modele: str, session_id: str) -> int | None:
    """Secondes, ou None. Une première question et une suite ne se mélangent pas : l'une relit tout, l'autre presque rien."""
    from backend.conversation.tours import TourRow

    lignes = session.execute(
        select(TourRow.session_id, TourRow.metriques).where(TourRow.modele == modele, TourRow.statut == "termine")
        .order_by(TourRow.debut.desc()).limit(TOURS_LUS)).all()
    premiere = session.execute(select(TourRow.id).where(
        TourRow.session_id == session_id, TourRow.statut == "termine").limit(1)).first() is None
    restants: dict[str, int] = {}
    for sid, _ in lignes:
        restants[sid] = restants.get(sid, 0) + 1
    vus: list[float] = []
    for sid, brut in lignes:  # du plus récent au plus ancien : le dernier rencontré d'une conversation est son premier tour
        restants[sid] -= 1
        ttft = _ttft(brut)
        if ttft is not None and (restants[sid] == 0) == premiere:
            vus.append(ttft)
    if len(vus) < TOURS_MINIMUM:
        return None
    return max(1, round(statistics.median(vus[:TOURS_GARDES])))


def prevoir(modele: str, session_id: str) -> int | None:
    """Ne lève jamais : une prévision absente n'arrête pas une réponse."""
    try:
        from backend.conversation.tours import _session_db

        with _session_db() as session:
            return attente_prevue(session, modele, session_id)
    except Exception:  # noqa: BLE001
        logger.debug("attente non prévue", exc_info=True)
        return None
