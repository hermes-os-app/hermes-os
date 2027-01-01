"""Quelles compétences un rôle demande. Un rôle se note sur la moyenne des siennes, à parts égales.

Absents exprès : l'embedding, le reranker, l'OCR et la perception ne conversent pas ; ils gardent leurs essais propres.
"""
from __future__ import annotations

from typing import Callable

from backend.benchmark_suite.echelle import code, contexte, outils, raisonnement, redaction, relecture, vision
from backend.benchmark_suite.echelle.epreuve import Epreuve

COMPETENCES: dict[str, tuple[str, Callable[[int, int], Epreuve]]] = {
    "outils": ("Outils et agent", outils.engendrer),
    "code": ("Code", code.engendrer),
    "raisonnement": ("Raisonnement", raisonnement.engendrer),
    "relecture": ("Relecture", relecture.engendrer),
    "redaction": ("Rédaction en français", redaction.engendrer),
    "contexte": ("Contexte long", contexte.engendrer),
    "vision": ("Vision", vision.engendrer),
}

#: Rôles de `config/models.yaml`.
ROLES: dict[str, tuple[str, ...]] = {
    "swift": ("redaction", "raisonnement"),
    "standard": ("outils", "redaction", "raisonnement"),
    "standard_qualite": ("outils", "redaction", "raisonnement"),
    "chat_long": ("contexte", "outils", "redaction"),
    "orchestrator": ("outils", "raisonnement", "contexte"),
    "code": ("code", "outils"),
    "code_agentic": ("code", "outils", "contexte"),
    "reasoning": ("raisonnement", "code"),
    "reasoning_escalation": ("raisonnement", "code"),
    "vision": ("vision",),
    "security": ("relecture", "raisonnement"),
    "resume_fond": ("contexte", "redaction"),
    "double_check": ("relecture", "raisonnement"),
    "advanced_analysis": ("raisonnement", "contexte", "relecture"),
}

#: Tri de cinq minutes : (compétence, niveau, graine). Il écarte un modèle cassé, il ne classe personne.
TRI: tuple[tuple[str, int, int], ...] = (
    ("outils", 1, 0), ("outils", 1, 1), ("outils", 2, 0), ("outils", 2, 1), ("redaction", 1, 0), ("raisonnement", 1, 0),
    ("raisonnement", 1, 1), ("code", 1, 0), ("code", 1, 1))


def engendrer(competence: str, niveau: int, graine: int) -> Epreuve:
    return COMPETENCES[competence][1](niveau, graine)
