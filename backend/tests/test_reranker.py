"""Cross-encoder reranking (G-46 2/2) — backend/memory/reranker.py and
LlamaCppClient.rerank(), the one llama-server endpoint with no OpenAI/
Ollama equivalent to mirror."""
from __future__ import annotations

import json

import httpx
import pytest

from backend.connectors.llamacpp_client import LlamaCppClient


class _FakeManager:
    base_url = "http://127.0.0.1:8090"

    async def ensure(self, profile) -> bool:
        return False


def _rerank_client(body: dict, monkeypatch) -> LlamaCppClient:
    monkeypatch.setattr(
        "backend.connectors.llamacpp_client.resolve_profile", lambda model, ctx: object(),
    )
    client = LlamaCppClient(manager=_FakeManager())
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=json.dumps(body))),
    )
    return client


@pytest.mark.asyncio
async def test_rerank_returns_the_raw_results_list(monkeypatch):
    body = {"results": [{"index": 0, "relevance_score": 0.9},
                        {"index": 1, "relevance_score": 0.1}],
            "usage": {"prompt_tokens": 42}}
    client = _rerank_client(body, monkeypatch)
    results = await client.rerank("qwen3-reranker-0.6b", "q", ["a", "b"])
    assert results == body["results"]


@pytest.mark.asyncio
async def test_rerank_module_sorts_by_relevance_and_attaches_documents(monkeypatch):
    from backend.memory import reranker as reranker_module

    body = {"results": [{"index": 0, "relevance_score": 0.1},
                        {"index": 1, "relevance_score": 0.9}]}

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def rerank(self, model, query, documents):
            return body["results"]

        async def aclose(self):
            pass

    monkeypatch.setattr(reranker_module, "LlamaCppClient", _FakeClient)
    monkeypatch.setattr(
        reranker_module, "load_models_config",
        lambda: {"roles": {"reranker": {"model": "qwen3-reranker-0.6b"}}},
    )

    out = await reranker_module.rerank("q", ["passage bas", "passage haut"])
    assert [r["document"] for r in out] == ["passage haut", "passage bas"]
    assert out[0]["relevance_score"] == 0.9


@pytest.mark.asyncio
async def test_rerank_module_is_a_noop_on_no_documents(monkeypatch):
    from backend.memory import reranker as reranker_module

    assert await reranker_module.rerank("q", []) == []


@pytest.mark.asyncio
async def test_rerank_module_raises_without_the_role(monkeypatch):
    from backend.memory import reranker as reranker_module

    monkeypatch.setattr(reranker_module, "load_models_config", lambda: {"roles": {}})
    with pytest.raises(reranker_module.RerankerRoleMissingError):
        await reranker_module.rerank("q", ["a"])
