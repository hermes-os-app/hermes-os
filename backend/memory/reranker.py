"""Cross-encoder reranking (G-46 2/2) — a real relevance score for a
query/passage pair, not the cosine distance an embedding ANN search
already gives.

Deliberately not threaded into `DocumentStore.search()`/`EchoAgent.recall()`:
those are synchronous, called from a synchronous MCP tool
(`memory_search`), and reranking is real GPU work that evicts whatever
the shared llama.cpp rotation is currently serving (measured
~2.5-4s reload afterward — see experiments/specialises-cpu-vs-gpu/
RAPPORT.md). Wiring it into every search would pay that cost on every
call whether or not a caller wanted it. Exposed instead as its own
step — `rerank_passages` (backend/mcp_server/server.py) — so a caller
who already has candidates (e.g. from `memory_search`) reorders them
only when it decides the extra latency is worth it: on demand, not
by default.

Amended 2026-09-28: `/research` (Minerva) is now such a caller — measured
worth it there (experiments/reranker-research/: right document first in
14/16 questions against 11/16 by embedding alone, off-topic rejected by
four orders of magnitude, ~6 s of GPU swapping on a 31-37 s answer).
`DocumentStore.search()` and `EchoAgent.recall()` stay unranked.
"""
from __future__ import annotations

from backend.connectors.llamacpp_client import LlamaCppClient
from backend.core.config import load_models_config


class RerankerRoleMissingError(RuntimeError):
    """No `reranker` role in config/models.yaml — not a call-time failure."""


async def rerank(query: str, documents: list[str]) -> list[dict]:
    """Rerank `documents` against `query`. Returns one dict per input
    document — `{"index", "document", "relevance_score"}` — sorted by
    `relevance_score` descending. `[]` in, `[]` out, no server touched."""
    if not documents:
        return []
    roles = (load_models_config() or {}).get("roles", {})
    role = roles.get("reranker")
    if role is None:
        raise RerankerRoleMissingError("No 'reranker' role in config/models.yaml")

    client = LlamaCppClient()
    try:
        raw = await client.rerank(role["model"], query, documents)
    finally:
        await client.aclose()

    scored = [
        {"index": r["index"], "document": documents[r["index"]],
         "relevance_score": r["relevance_score"]}
        for r in raw
    ]
    scored.sort(key=lambda r: -r["relevance_score"])
    return scored
