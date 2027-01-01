"""Embedding Index for HOS-047 — abstraction over local embedding models.

G-46 (2026-09-27, RetrievalEngine chantier): `embed()` generated hash
vectors "for development", and nothing ever called `configure()` to
replace them — the defect the roadmap's original G-46 note documented.
Real embeddings now come from the same CPU-resident service EchoAgent
uses (`backend/embeddings/client.py`). This is the circuit
`MemoryManager.search()`/`.index_text()` actually serve at
`/api/v1/memory/search`·`/index` — see CHANGELOG's G-46 (2/2)
"découverte annexe": under `/api/v1`, the only base the Cockpit knows,
it is this circuit that answers, not `EchoAgent`'s identically-named
routes.
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from backend.core.config import get_settings
from backend.embeddings.client import EmbeddingClient


class EmbeddingIndex:
    """Cosine-similarity search over real embeddings from
    `hermes-os-embedding.service`. `dimension` is no longer chosen here —
    it is whatever that service's model returns — kept as a constructor
    parameter only so existing callers that pass it don't break; it has
    no effect on the vectors produced.
    """

    def __init__(
        self, dimension: int = 128, on_event: Optional[Callable] = None,
        client: Optional[EmbeddingClient] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_event = on_event
        self._dimension = dimension
        self._embeddings: dict[str, list[float]] = {}  # entity_id → vector
        self._model_name = "hermes-os-embedding"
        if client is not None:
            self._client = client
        else:
            settings = get_settings()
            self._client = EmbeddingClient(
                f"http://{settings.embedding_service_host}:{settings.embedding_service_port}"
            )

    def configure(self, model_name: str, dimension: int = 0) -> None:
        """Kept for callers that named a model before this pointed at a
        real service — the service's own model is what actually runs;
        this only relabels `_model_name` for display."""
        self._model_name = model_name
        if dimension:
            self._dimension = dimension

    def embed(self, text: str) -> list[float]:
        """Real embedding from `hermes-os-embedding.service`. Raises
        `EmbeddingServiceError` (via the client) rather than falling back
        to a fake vector — a silent fallback here would be exactly the
        false success this module existed to fix."""
        return self._client.embed([text])[0]

    def index(self, entity_id: str, text: str) -> list[float]:
        vec = self.embed(text)
        with self._lock:
            self._embeddings[entity_id] = vec
        return vec

    def search(self, query: str, limit: int = 10) -> list[tuple[str, float]]:
        """Cosine similarity search. Returns (entity_id, score)."""
        query_vec = self.embed(query)
        results: list[tuple[str, float]] = []

        with self._lock:
            for eid, vec in self._embeddings.items():
                score = self._cosine_similarity(query_vec, vec)
                results.append((eid, score))

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:limit]

    def get_embedding(self, entity_id: str) -> Optional[list[float]]:
        return self._embeddings.get(entity_id)

    def remove(self, entity_id: str) -> bool:
        with self._lock:
            return self._embeddings.pop(entity_id, None) is not None

    def count(self) -> int:
        return len(self._embeddings)

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(x * x for x in b) ** 0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)
