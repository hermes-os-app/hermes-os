"""StreamChunk's "usage" kind — token/timing counters, both backends.

Before this, neither client reported how many tokens a call actually
used: `chat()`'s metadata carried only `model`/`provider`/`fournisseur`.
A benchmark or any other caller wanting tok/s had nothing but wall-clock
time and character counts to estimate from — the same trap CLAUDE.md
names for a truncated response mistaken for a reasoning failure. These
tests pin the real counters landing in `metadata["usage"]`, and that a
response with no usage reported (an older server, or an SSE line this
parser doesn't recognise) never fabricates one.
"""
from __future__ import annotations

import json

import httpx
import pytest

from backend.connectors.llamacpp_client import LlamaCppClient
from backend.connectors.ollama_client import OllamaClient

pytestmark = pytest.mark.asyncio


# ── Ollama: usage lands on the final, done=true chunk ──────────────────

def _ollama_body(*content_pairs, **done_fields):
    lines = [json.dumps({"message": {"content": text}}) for text in content_pairs]
    lines.append(json.dumps({"done": True, **done_fields}))
    return "\n".join(lines) + "\n"


def _ollama_client(body: str) -> OllamaClient:
    client = OllamaClient("http://127.0.0.1:11434")
    client._client = httpx.AsyncClient(
        base_url="http://127.0.0.1:11434",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
    )
    return client


async def test_ollama_chat_events_yields_a_usage_chunk_from_the_done_line():
    body = _ollama_body("hi", prompt_eval_count=12, eval_count=4,
                         prompt_eval_duration=1_000_000, eval_duration=2_000_000,
                         load_duration=500_000, total_duration=3_500_000)

    chunks = [c async for c in _ollama_client(body).chat_events("m", [])]

    assert [c.kind for c in chunks] == ["content", "usage"]
    assert chunks[1].data == {
        "prompt_eval_count": 12, "eval_count": 4,
        "prompt_eval_duration": 1_000_000, "eval_duration": 2_000_000,
        "load_duration": 500_000, "total_duration": 3_500_000,
        "provider": "ollama", "max_tokens_requested": None,
    }


async def test_ollama_chat_events_reports_done_reason_as_finish_reason():
    body = _ollama_body("hi", eval_count=1, done_reason="length")

    chunks = [c async for c in _ollama_client(body).chat_events("m", [])]

    assert chunks[1].data["finish_reason"] == "length"


async def test_ollama_chat_events_sends_num_predict_when_max_tokens_given():
    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, text=_ollama_body("hi"))

    client = OllamaClient("http://127.0.0.1:11434")
    client._client = httpx.AsyncClient(
        base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(_handler),
    )

    _ = [c async for c in client.chat_events("m", [], max_tokens=256)]

    assert captured["payload"]["options"]["num_predict"] == 256


async def test_ollama_chat_events_reports_no_usage_chunk_when_absent():
    """An older Ollama build that omits the counters must not make this
    client invent zeros — no usage chunk at all, not a fabricated one."""
    body = _ollama_body("hi")

    chunks = [c async for c in _ollama_client(body).chat_events("m", [])]

    assert [c.kind for c in chunks] == ["content"]


async def test_ollama_chat_captures_usage_in_metadata():
    body = _ollama_body("hi", prompt_eval_count=1, eval_count=1)

    response = await _ollama_client(body).chat([{"role": "user", "content": "hi"}], model="m")

    assert response.content == "hi"
    assert response.metadata["usage"] == {
        "prompt_eval_count": 1, "eval_count": 1,
        "provider": "ollama", "max_tokens_requested": None,
    }


# ── llama.cpp: usage/timings via the OpenAI stream_options contract ────

class _FakeManager:
    base_url = "http://127.0.0.1:8090"

    async def ensure(self, profile) -> bool:
        return False


def _sse(*events: dict) -> str:
    lines = [f"data: {json.dumps(event)}" for event in events]
    lines.append("data: [DONE]")
    return "\n\n".join(lines) + "\n\n"


def _llamacpp_client(body: str, monkeypatch) -> LlamaCppClient:
    monkeypatch.setattr(
        "backend.connectors.llamacpp_client.resolve_profile",
        lambda model, ctx: object(),
    )
    client = LlamaCppClient(manager=_FakeManager())
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
    )
    return client


async def test_llamacpp_chat_events_yields_a_trailing_usage_chunk(monkeypatch):
    body = _sse(
        {"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
    )

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [])]

    assert [c.kind for c in chunks] == ["content", "usage"]
    assert chunks[1].data == {
        "prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7,
        "provider": "llamacpp", "finish_reason": "stop",
        "max_tokens_requested": None, "reasoning_effort_requested": None,
        "reasoning_budget_requested": None, "reasoning_chars": None,
    }


async def test_llamacpp_chat_events_reads_timings_attached_to_the_finish_chunk(monkeypatch):
    """Some llama.cpp builds attach `timings` directly to the
    finish_reason chunk instead of a separate usage-only one."""
    body = _sse(
        {"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}],
         "timings": {"prompt_n": 3, "predicted_n": 2, "predicted_per_second": 40.0}},
    )

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [])]

    assert [c.kind for c in chunks] == ["content", "usage"]
    assert chunks[1].data == {
        "timings": {"prompt_n": 3, "predicted_n": 2, "predicted_per_second": 40.0},
        "provider": "llamacpp", "finish_reason": "stop",
        "max_tokens_requested": None, "reasoning_effort_requested": None,
        "reasoning_budget_requested": None, "reasoning_chars": None,
    }


async def test_llamacpp_chat_events_reports_no_usage_chunk_when_absent(monkeypatch):
    body = _sse({"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]})

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [])]

    assert [c.kind for c in chunks] == ["content"]


async def test_llamacpp_chat_captures_usage_in_metadata(monkeypatch):
    body = _sse(
        {"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
    )

    response = await _llamacpp_client(body, monkeypatch).chat(
        [{"role": "user", "content": "hi"}], model="m")

    assert response.content == "hi"
    assert response.metadata["usage"] == {
        "prompt_tokens": 1, "completion_tokens": 1,
        "provider": "llamacpp", "finish_reason": "stop",
        "max_tokens_requested": None, "reasoning_effort_requested": None,
        "reasoning_budget_requested": None, "reasoning_chars": None,
    }


async def test_llamacpp_chat_events_requests_usage_in_the_stream(monkeypatch):
    """Without `stream_options.include_usage`, llama-server never sends the
    trailing usage event at all — this pins that the request actually
    asks for it, not just that this test's fake happens to include one."""
    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, text=_sse(
            {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]},
        ))

    monkeypatch.setattr(
        "backend.connectors.llamacpp_client.resolve_profile",
        lambda model, ctx: object(),
    )
    client = LlamaCppClient(manager=_FakeManager())
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))

    _ = [c async for c in client.chat_events("m", [])]

    assert captured["payload"]["stream_options"] == {"include_usage": True}


# ── reasoning config: max_tokens/reasoning_effort/reasoning_budget_tokens ──
#
# Regression for a real bug (2026-09-25): TaskSpec/InferenceProfile carried
# max_tokens end to end, but neither client's chat_events ever put it on
# the wire — every benchmark task ran with no generation cap at all,
# bounded only by its own wall-clock timeout. reasoning_effort and
# reasoning_budget_tokens never existed anywhere in this codebase before.

def _capture_payload(monkeypatch) -> tuple[LlamaCppClient, dict]:
    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, text=_sse(
            {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]},
        ))

    monkeypatch.setattr(
        "backend.connectors.llamacpp_client.resolve_profile",
        lambda model, ctx: object(),
    )
    client = LlamaCppClient(manager=_FakeManager())
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    return client, captured


async def test_llamacpp_chat_events_sends_max_tokens_on_the_wire(monkeypatch):
    client, captured = _capture_payload(monkeypatch)

    _ = [c async for c in client.chat_events("m", [], max_tokens=512)]

    assert captured["payload"]["max_tokens"] == 512


async def test_llamacpp_chat_events_omits_max_tokens_when_not_given(monkeypatch):
    client, captured = _capture_payload(monkeypatch)

    _ = [c async for c in client.chat_events("m", [])]

    assert "max_tokens" not in captured["payload"]


async def test_llamacpp_chat_events_sends_reasoning_effort(monkeypatch):
    client, captured = _capture_payload(monkeypatch)

    _ = [c async for c in client.chat_events("m", [], reasoning_effort="high")]

    assert captured["payload"]["reasoning_effort"] == "high"


async def test_llamacpp_chat_events_sends_reasoning_budget_tokens(monkeypatch):
    client, captured = _capture_payload(monkeypatch)

    _ = [c async for c in client.chat_events("m", [], reasoning_budget_tokens=2000)]

    assert captured["payload"]["reasoning_budget_tokens"] == 2000
    # A finite budget also asks the server to inject a detectable marker
    # when the budget runs out — see the exhaustion tests below.
    from backend.connectors.llamacpp_client import REASONING_BUDGET_EXHAUSTED_MARKER
    assert captured["payload"]["reasoning_budget_message"] == REASONING_BUDGET_EXHAUSTED_MARKER


async def test_llamacpp_chat_events_unrestricted_budget_sends_no_marker(monkeypatch):
    """-1 (unrestricted) and 0 (no thinking) never exhaust — asking the
    server to inject an exhaustion marker for either would be nonsensical."""
    client, captured = _capture_payload(monkeypatch)

    _ = [c async for c in client.chat_events("m", [], reasoning_budget_tokens=-1)]

    assert captured["payload"]["reasoning_budget_tokens"] == -1
    assert "reasoning_budget_message" not in captured["payload"]


async def test_llamacpp_chat_events_detects_reasoning_budget_exhaustion(monkeypatch):
    from backend.connectors.llamacpp_client import REASONING_BUDGET_EXHAUSTED_MARKER

    body = _sse(
        {"choices": [{"delta": {
            "reasoning_content": f"thinking... {REASONING_BUDGET_EXHAUSTED_MARKER}",
        }, "finish_reason": None}]},
        {"choices": [{"delta": {"content": "42"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 10}},
    )

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events(
        "m", [], reasoning_budget_tokens=50)]

    usage = next(c for c in chunks if c.kind == "usage")
    assert usage.data["reasoning_budget_exhausted"] is True
    assert usage.data["reasoning_chars"] == len(
        f"thinking... {REASONING_BUDGET_EXHAUSTED_MARKER}")


async def test_llamacpp_chat_events_budget_not_exhausted_when_marker_absent(monkeypatch):
    body = _sse(
        {"choices": [{"delta": {"reasoning_content": "a short thought"},
                     "finish_reason": None}]},
        {"choices": [{"delta": {"content": "42"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 10}},
    )

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events(
        "m", [], reasoning_budget_tokens=5000)]

    usage = next(c for c in chunks if c.kind == "usage")
    assert usage.data["reasoning_budget_exhausted"] is False


async def test_llamacpp_chat_events_reasoning_fields_absent_without_a_finite_budget(monkeypatch):
    """No finite budget was requested — reasoning_budget_exhausted must not
    appear at all (None would be a lie about "not exhausted"; the question
    doesn't apply)."""
    body = _sse(
        {"choices": [{"delta": {"reasoning_content": "thinking"},
                     "finish_reason": None}]},
        {"choices": [{"delta": {"content": "42"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 10}},
    )

    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [])]

    usage = next(c for c in chunks if c.kind == "usage")
    assert "reasoning_budget_exhausted" not in usage.data
    assert usage.data["reasoning_chars"] == len("thinking")


async def test_strata_separe_la_vitesse_des_comptes_et_l_appel_reste_unique(monkeypatch):
    """Strata 0.2.41 : `timings` sur l'événement de fin, `usage` seul dans le suivant. Deux fragments : le banc perdait la vitesse de
    quatre modèles et le chat comptait l'appel deux fois (2026-12-27)."""
    from backend.benchmark_suite.telemetry import measured_call

    timings = {"prompt_n": 100, "prompt_ms": 50.0, "prompt_per_second": 2000.0, "predicted_n": 7, "predicted_ms": 100.0, "predicted_per_second": 70.0}
    body = _sse(
        {"choices": [{"delta": {"content": "hi"}, "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}], "timings": timings},
        {"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 7}},
    )
    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [], num_ctx=4096)]
    assert [c.kind for c in chunks] == ["content", "usage"]
    assert chunks[1].data["prompt_tokens"] == 120 and chunks[1].data["timings"] == timings and chunks[1].data["finish_reason"] == "stop"
    _, _, mesures = await measured_call(_llamacpp_client(body, monkeypatch), "m", [], num_ctx=4096)
    assert mesures.generation_tokens_per_s == 70.0 and mesures.prompt_tokens_per_s == 2000.0 and mesures.output_tokens == 7


async def test_des_timings_sans_usage_sont_quand_meme_rendus(monkeypatch):
    body = _sse({"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}], "timings": {"predicted_n": 3, "predicted_ms": 30.0}})
    chunks = [c async for c in _llamacpp_client(body, monkeypatch).chat_events("m", [], num_ctx=4096)]
    assert [c.kind for c in chunks] == ["content", "usage"] and chunks[1].data["timings"]["predicted_n"] == 3
