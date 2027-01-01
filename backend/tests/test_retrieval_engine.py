"""RetrievalEngine.search() — G-46 (2026-09-27). `top_ids` (the embedding
ranking) used to be computed and then discarded: real embeddings in
EmbeddingIndex would have changed nothing without this wiring. A fake
embedding index (duck-typed, no network) stands in for the real
CPU-resident service — these tests are about the ranking logic, not
about `hermes-os-embedding.service` being up."""
from __future__ import annotations

from backend.memory.document_memory import DocumentMemoryStore
from backend.memory.episodic_memory import EpisodicMemoryStore
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import DocumentMemory
from backend.memory.procedural_memory import ProceduralMemoryStore
from backend.memory.retrieval_engine import RetrievalEngine
from backend.memory.semantic_memory import SemanticMemoryStore


class _FakeEmbeddings:
    """Returns a fixed ranking regardless of the query — the engine under
    test only needs to consume `(entity_id, score)` pairs correctly."""

    def __init__(self, ranking: list[tuple[str, float]]) -> None:
        self._ranking = ranking

    def search(self, query: str, limit: int) -> list[tuple[str, float]]:
        return self._ranking[:limit]


def _engine(ranking: list[tuple[str, float]]) -> tuple[RetrievalEngine, DocumentMemoryStore]:
    documents = DocumentMemoryStore()
    engine = RetrievalEngine(
        episodic=EpisodicMemoryStore(),
        semantic=SemanticMemoryStore(),
        procedural=ProceduralMemoryStore(),
        documents=documents,
        graph=KnowledgeGraph(),
        embeddings=_FakeEmbeddings(ranking),
    )
    return engine, documents


def test_a_document_ranked_by_embedding_gets_the_real_cosine_score():
    doc = DocumentMemory(document_id="doc-1", title="Cache KV", content="...", summary="le cache KV")
    engine, documents = _engine([("doc-1", 0.93)])
    documents.index(doc)

    results = engine.search("cache KV", memory_types=["document"])

    assert [r.score for r in results if r.source_id == "doc-1"] == [0.93]
    assert results[0].justification == "Embedding similarity match"


def test_an_embedding_id_naming_no_known_document_is_skipped_not_crashed():
    """The raw /memory/index route can index an entity_id under no
    document — this must not surface as a phantom result."""
    engine, _documents = _engine([("some-arbitrary-entity-id", 0.99)])

    results = engine.search("anything", memory_types=["document"])

    assert results == []


def test_a_document_matched_by_both_embedding_and_keyword_appears_once():
    doc = DocumentMemory(document_id="doc-1", title="Cache KV", content="le cache KV grandit",
                         summary="le cache KV")
    engine, documents = _engine([("doc-1", 0.93)])
    documents.index(doc)

    results = engine.search("cache KV", memory_types=["document"])

    assert len([r for r in results if r.source_id == "doc-1"]) == 1
    assert results[0].score == 0.93, "the embedding score wins over the hardcoded keyword score"


def test_a_keyword_only_match_keeps_its_hardcoded_score():
    doc = DocumentMemory(document_id="doc-2", title="Autre document", content="rien à voir",
                         summary="rien à voir")
    engine, documents = _engine([])  # no embedding ranking at all
    documents.index(doc)

    results = engine.search("Autre", memory_types=["document"])

    assert results[0].score == 0.6
    assert results[0].justification == "Document content match"
