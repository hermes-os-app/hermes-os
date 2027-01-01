"""telemetry.measured_call: TTFT, token accounting, and that llama.cpp's
and Ollama's very different usage shapes both normalize to the same
fields — a caller must never need to know which backend answered.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from backend.benchmark_suite import telemetry
from backend.connectors.ollama_client import StreamChunk


@dataclass
class _FakeClient:
    chunks: list[StreamChunk]
    calls: list[dict] = field(default_factory=list)

    async def chat_events(self, model, messages, **kwargs):
        self.calls.append({"model": model, "messages": messages, **kwargs})
        for chunk in self.chunks:
            yield chunk


@pytest.fixture(autouse=True)
def _no_real_vram_sampling(monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.resources.vram_physique.occupation_physique_octets",
        lambda *a, **k: 2_000_000_000,
    )


async def test_measures_ttft_and_concatenates_content():
    client = _FakeClient(chunks=[
        StreamChunk("content", "Hel"), StreamChunk("content", "lo"),
    ])

    content, tool_calls, sample = await telemetry.measured_call(
        client, "m", [{"role": "user", "content": "hi"}], num_ctx=8192)

    assert content == "Hello"
    assert tool_calls == []
    assert sample.ttft_s is not None
    assert sample.duration_s >= 0


async def test_passes_model_and_num_ctx_through_to_the_client():
    client = _FakeClient(chunks=[StreamChunk("content", "ok")])

    await telemetry.measured_call(client, "gpt-oss-20b-128k",
                                   [{"role": "user", "content": "hi"}], num_ctx=65536)

    assert client.calls[0]["model"] == "gpt-oss-20b-128k"
    assert client.calls[0]["num_ctx"] == 65536


async def test_normalizes_ollama_shaped_usage():
    client = _FakeClient(chunks=[
        StreamChunk("content", "hi"),
        StreamChunk("usage", "", data={
            "prompt_eval_count": 10, "eval_count": 20,
            "prompt_eval_duration": 1_000_000_000, "eval_duration": 2_000_000_000,
        }),
    ])

    _, _, sample = await telemetry.measured_call(
        client, "m", [], num_ctx=8192)

    assert sample.input_tokens == 10
    assert sample.output_tokens == 20
    assert sample.generation_tokens_per_s == 10.0  # 20 tokens / 2s
    assert sample.prompt_tokens_per_s == 10.0  # 10 tokens / 1s


async def test_normalizes_llamacpp_shaped_usage_with_timings():
    client = _FakeClient(chunks=[
        StreamChunk("content", "hi"),
        StreamChunk("usage", "", data={
            "prompt_tokens": 5, "completion_tokens": 8,
            "timings": {"prompt_n": 5, "predicted_n": 8,
                       "predicted_ms": 4000.0, "prompt_ms": 500.0},
        }),
    ])

    _, _, sample = await telemetry.measured_call(client, "m", [], num_ctx=8192)

    assert sample.input_tokens == 5
    assert sample.output_tokens == 8
    assert sample.generation_tokens_per_s == 2.0  # 8 tokens / 4s
    assert sample.prompt_tokens_per_s == 10.0  # 5 tokens / 0.5s


async def test_no_usage_chunk_leaves_token_counts_none_not_zero():
    client = _FakeClient(chunks=[StreamChunk("content", "hi")])

    _, _, sample = await telemetry.measured_call(client, "m", [], num_ctx=8192)

    assert sample.input_tokens is None
    assert sample.output_tokens is None


async def test_captures_tool_calls():
    calls = [{"function": {"name": "calculator", "arguments": {"a": 1}}}]
    client = _FakeClient(chunks=[
        StreamChunk("tool_calls", "", tool_calls=calls),
    ])

    content, tool_calls_out, _ = await telemetry.measured_call(
        client, "m", [], num_ctx=8192, tools=[{"type": "function"}])

    assert content == ""
    assert tool_calls_out == calls


def test_merge_load_time_sets_load_and_warmup_without_touching_the_rest():
    from backend.benchmark_suite.schema import TelemetrySample

    base = TelemetrySample(duration_s=5.0, output_tokens=10)
    merged = telemetry.merge_load_time(base, load_s=12.0, warmup_s=1.0)

    assert merged.load_s == 12.0
    assert merged.warmup_s == 1.0
    assert merged.duration_s == 5.0
    assert merged.output_tokens == 10
