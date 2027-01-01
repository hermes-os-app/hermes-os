"""Le `KnowledgeService` du processus, posé par le démarrage du backend.

Un seul par processus : deux services écriraient le même vault avec deux
verrous différents. Les outils MCP, les routes et le compilateur de
contexte le lisent ici ; hors backend (tests, CLI), chacun construit le
sien explicitement.
"""
from __future__ import annotations

from backend.knowledge.service import KnowledgeService

_service: KnowledgeService | None = None


def poser(service: KnowledgeService | None) -> None:
    global _service
    _service = service


def service() -> KnowledgeService | None:
    return _service
