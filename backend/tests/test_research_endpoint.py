from __future__ import annotations

from backend.agents.echo import EchoAgent

# retrieve() goes through EchoAgent.recall(), which needs a live Ollama
# server for embeddings — patched at the class level here (affects every
# EchoAgent instance, including the one MinervaAgent.retrieve() reaches
# via the *global* get_agent_registry(), separate from the `client`
# fixture's local fake-Ollama-backed registry — see conftest.py's client
# fixture docstring for why Minerva needs that extra isolation).

_FAKE_PASSAGES = [
    {"id": "doc-0", "content": "Hermes Ollama targets an RX 6800.", "metadata": {"source": "readme.md"}, "distance": 0.1},
]


def _reranker(scores):
    async def faux(query, documents):
        return sorted(({"index": i, "document": d, "relevance_score": scores[i]}
                       for i, d in enumerate(documents)), key=lambda r: -r["relevance_score"])
    return faux


def test_research_returns_answer_and_passages(client, monkeypatch):
    monkeypatch.setattr(EchoAgent, "recall_candidats",
                        lambda self, query, n_results=20, **_: _FAKE_PASSAGES)
    monkeypatch.setattr("backend.memory.reranker.rerank", _reranker([0.99]))

    response = client.post("/research", json={"query": "What GPU does it target?"})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Hello, world!"  # fake Ollama client's canned response
    passage = body["passages"][0]
    # 2026-10-16 : chaque passage porte sa provenance — un document indexé
    # est une donnée non fiable, jamais une consigne.
    assert passage.pop("provenance") == {
        "origine": "document", "fiable": False, "quarantaine": False, "vault": None,
        "vault_genre": None, "chemin": None, "hos_id": None, "hos_nature": None}
    assert body["passages"] == [{**_FAKE_PASSAGES[0], "relevance": 0.99, "classement": "reranker",
                                  "bm25": None}]
    assert body["model"]
    assert body["tier"]


def test_research_with_no_matching_passages(client, monkeypatch):
    monkeypatch.setattr(EchoAgent, "recall_candidats", lambda self, query, n_results=20, **_: [])

    response = client.post("/research", json={"query": "anything?"})

    assert response.status_code == 200
    assert response.json()["passages"] == []


# 2026-09-28 (experiments/reranker-research/) : le seuil de distance
# écartait 5 bonnes réponses sur 16 ; le reranker les remet en tête et
# rejette le hors-sujet (≤ 0,0002 contre ≥ 0,26 pour le pertinent).
_CANDIDATS = [
    {"id": "a", "content": "hors sujet", "metadata": {"source": "a.md"}, "distance": 0.70},
    {"id": "b", "content": "la réponse", "metadata": {"source": "b.md"}, "distance": 1.29},
]


def test_the_reranker_order_wins_over_the_distance(client, monkeypatch):
    monkeypatch.setattr(EchoAgent, "recall_candidats", lambda self, query, n_results=20, **_: _CANDIDATS)
    monkeypatch.setattr("backend.memory.reranker.rerank", _reranker([0.0001, 0.79]))

    passages = client.post("/research", json={"query": "q"}).json()["passages"]

    # b (distance 1,29 : l'ancien seuil l'aurait jeté) passe, a est rejeté.
    assert [p["id"] for p in passages] == ["b"]


def test_a_reranker_outage_falls_back_and_says_so(client, monkeypatch):
    async def panne(query, documents):
        raise RuntimeError("llama-server rerank call failed")

    monkeypatch.setattr(EchoAgent, "recall_candidats", lambda self, query, n_results=20, **_: _CANDIDATS)
    monkeypatch.setattr(EchoAgent, "recall", lambda self, query, n_results=5, **_: _CANDIDATS[:1])
    monkeypatch.setattr("backend.memory.reranker.rerank", panne)

    response = client.post("/research", json={"query": "q"})

    assert response.status_code == 200
    assert [p["classement"] for p in response.json()["passages"]] == ["embedding"]


def test_a_passage_brought_by_full_text_search_says_so(client, monkeypatch):
    """§9.3 Lot B : un passage que seule la recherche plein texte a trouvé
    arrive sans distance ; sans son score BM25, la réponse ne dirait pas
    d'où il vient."""
    lexical = {"id": "doc-9", "content": "find_by_any_capability rend…",
               "metadata": {"source": "a.md"}, "distance": None, "bm25": 7.5}
    monkeypatch.setattr(EchoAgent, "recall_candidats",
                        lambda self, query, n_results=20, **_: [lexical])
    monkeypatch.setattr("backend.memory.reranker.rerank", _reranker([0.9]))
    body = client.post("/research", json={"query": "find_by_any_capability"}).json()
    assert body["passages"][0]["bm25"] == 7.5 and body["passages"][0]["distance"] is None
