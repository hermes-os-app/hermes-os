"""Rappel proactif (refonte Mémoire, étape 5) : ce qui mérite que l'opérateur y revienne.

Règles seules, aucun modèle : un rappel doit pouvoir s'expliquer en une phrase et ne coûte pas
de GPU. Quatre motifs, du plus utile au moins urgent :
- `lie_a_l_actuel` : un souvenir en vigueur du projet en cours, ou dont les termes recoupent le contexte donné
  (sujets récents), qui n'a pas été servi aujourd'hui ;
- `decision_sans_suite` : une décision en vigueur que l'agent n'a jamais relue ;
- `dormante` : un souvenir en vigueur, jamais servi, plus ancien que `DORMANT_JOURS` ;
- `a_reverifier` : confirmé par un humain il y a plus de `REVERIF_JOURS`.
Les souvenirs en quarantaine (sans provenance) n'en font pas partie : leur sujet est la promotion.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from backend.memory import episodic
from backend.memory.confiance import filtrer
from backend.memory.trace_service import MemoireServie

DORMANT_JOURS = 14
REVERIF_JOURS = 90
SUITE_JOURS = 7


def _utc(d: datetime | None) -> datetime | None:
    return None if d is None else (d if d.tzinfo else d.replace(tzinfo=UTC))


def candidats(session: Session, *, maintenant: datetime | None = None, limite: int = 8,
              projet: str | None = None, contexte: str = "") -> list[dict]:
    maintenant = _utc(maintenant) or datetime.now(UTC)
    servis = {r[0] for r in session.query(MemoireServie.memory_id).distinct()}
    aujourdhui = {r[0] for r in session.query(MemoireServie.memory_id).filter(
        MemoireServie.servie_le >= maintenant.replace(tzinfo=None) - timedelta(days=1))}
    termes = {t.lower() for t in episodic._termes(contexte)} if contexte else set()
    sortie: list[dict] = []
    for e in filtrer([m for m in episodic.list_memories(session) if m.en_vigueur]):
        cree, verifie = _utc(e.created_at), _utc(e.verifie_le)
        age = (maintenant - cree).days if cree else 0
        motif = None
        mots = {t.lower() for t in episodic._termes(e.content or "")}
        if e.id not in aujourdhui and ((projet and e.project_id == projet) or (termes and len(termes & mots) >= 2)):
            motif = "lie_a_l_actuel"
        elif e.id not in servis and e.type == "decision" and age >= SUITE_JOURS:
            motif = "decision_sans_suite"
        elif verifie and maintenant - verifie > timedelta(days=REVERIF_JOURS):
            motif = "a_reverifier"
        elif e.id not in servis and e.utilise_le is None and age >= DORMANT_JOURS:
            motif = "dormante"
        if motif:
            sortie.append({"id": e.id, "motif": motif, "content": e.content, "age_jours": age})
    ordre = {"lie_a_l_actuel": 0, "decision_sans_suite": 1, "a_reverifier": 2, "dormante": 3}
    sortie.sort(key=lambda r: (ordre[r["motif"]], -r["age_jours"]))
    return sortie[:limite]
