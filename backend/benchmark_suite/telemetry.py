"""Measuring one model call — timing, tokens, VRAM/RAM peak.

Load time is measured separately from inference (the runner times
`LlamaServerManager.ensure()`/the first warmup call on its own — see
runner.py), because conflating "the model took 40s" with "the model took
14s to load plus 26s to answer" is exactly the trap CLAUDE.md names for a
truncated response mistaken for a reasoning failure: two different
questions need two different numbers.
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import replace
from typing import Any, Optional

from backend.benchmark_suite.schema import TelemetrySample

_VRAM_SAMPLE_INTERVAL_S = 0.5


async def _sample_vram_peak(stop: asyncio.Event) -> Optional[int]:
    """Best-effort peak VRAM (MB) sampled while a call runs — real GPU
    counter (vram_physique), not /api/ps: see CLAUDE.md, R-6 on why the
    latter under-reports. None if the platform can't be read at all."""
    from backend.runtime.resources.vram_physique import occupation_physique_octets

    peak_bytes: Optional[int] = None
    while not stop.is_set():
        try:
            sample = await asyncio.to_thread(occupation_physique_octets)
        except Exception:
            sample = None
        if sample is not None:
            peak_bytes = sample if peak_bytes is None else max(peak_bytes, sample)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=_VRAM_SAMPLE_INTERVAL_S)
    return peak_bytes // (1024 * 1024) if peak_bytes is not None else None


#: Fields a backend's usage chunk may carry straight through to
#: TelemetrySample, unchanged — set only when the backend actually
#: reported them (see llamacpp_client.chat_events for the llama.cpp side,
#: ollama_client.chat_events for Ollama's best-effort equivalents).
_PASSTHROUGH_USAGE_FIELDS = (
    "provider", "finish_reason", "max_tokens_requested",
    "reasoning_effort_requested", "reasoning_budget_requested",
    "reasoning_budget_exhausted", "reasoning_chars",
)


def _normalize_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Ollama's own field names and llama.cpp's (OpenAI usage + optional
    `timings`) both land here — normalized to one shape so the caller
    doesn't need to know which backend answered."""
    passthrough = {k: usage[k] for k in _PASSTHROUGH_USAGE_FIELDS if k in usage}

    if "eval_count" in usage or "prompt_eval_count" in usage:
        eval_count = int(usage.get("eval_count") or 0)
        prompt_eval_count = int(usage.get("prompt_eval_count") or 0)
        eval_duration_s = (usage.get("eval_duration") or 0) / 1e9
        prompt_eval_duration_s = (usage.get("prompt_eval_duration") or 0) / 1e9
        return passthrough | {
            "input_tokens": prompt_eval_count or None,
            "output_tokens": eval_count or None,
            "generation_tokens_per_s": (eval_count / eval_duration_s) if eval_duration_s > 0 else None,
            "prompt_tokens_per_s": (
                prompt_eval_count / prompt_eval_duration_s if prompt_eval_duration_s > 0 else None
            ),
        }

    timings = usage.get("timings") or {}
    output_tokens = usage.get("completion_tokens") or timings.get("predicted_n")
    input_tokens = usage.get("prompt_tokens") or timings.get("prompt_n")
    predicted_ms = timings.get("predicted_ms")
    prompt_ms = timings.get("prompt_ms")
    return passthrough | {
        "input_tokens": int(input_tokens) if input_tokens else None,
        "output_tokens": int(output_tokens) if output_tokens else None,
        "generation_tokens_per_s": (
            timings.get("predicted_per_second")
            or (output_tokens / (predicted_ms / 1000.0) if output_tokens and predicted_ms else None)
        ),
        "prompt_tokens_per_s": (
            timings.get("prompt_per_second")
            or (input_tokens / (prompt_ms / 1000.0) if input_tokens and prompt_ms else None)
        ),
    }


async def measured_call(
    client: Any, model: str, messages: list[dict[str, Any]], *,
    num_ctx: int, temperature: Optional[float] = 0.0, top_p: Optional[float] = None,
    think: Optional[bool] = None,
    tools: Optional[list[dict[str, Any]]] = None,
    max_tokens: Optional[int] = None,
    reasoning_effort: Optional[str] = None,
    reasoning_budget_tokens: Optional[int] = None,
) -> tuple[str, list[dict[str, Any]], TelemetrySample]:
    """Runs one chat_events call, measuring TTFT/duration/tokens/VRAM
    peak. Returns (content, tool_calls, telemetry) — tool_calls is the
    raw list from the last StreamChunk("tool_calls", ...), empty if none.
    """
    from backend.benchmark_suite.energie import Wattmetre, bilan

    stop = asyncio.Event()
    sampler = asyncio.ensure_future(_sample_vram_peak(stop))
    wattmetre = Wattmetre()
    wattmetre.demarrer()

    started = time.perf_counter()
    ttft: Optional[float] = None
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    try:
        async for chunk in client.chat_events(
            model, messages, num_ctx=num_ctx, temperature=temperature,
            top_p=top_p,
            think=think, tools=tools or None, max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        ):
            if ttft is None and chunk.kind in ("content", "thinking", "tool_calls"):
                ttft = time.perf_counter() - started
            if chunk.kind == "content":
                content_parts.append(chunk.text)
            elif chunk.kind == "tool_calls":
                tool_calls = chunk.tool_calls or []
            elif chunk.kind == "usage":
                usage = chunk.data or {}
    finally:
        ended = time.perf_counter()
        stop.set()
        vram_peak_mb = await sampler
        await wattmetre.arreter()

    duration = ended - started
    normalized = _normalize_usage(usage)
    energie = bilan(
        wattmetre.echantillons, debut=started,
        premier_jeton=(started + ttft) if ttft is not None else None,
        fin=ended, jetons_sortie=normalized.get("output_tokens"),
        repos_w=wattmetre.repos_w,
    )
    telemetry = TelemetrySample(
        ttft_s=ttft, duration_s=duration, vram_peak_mb=vram_peak_mb,
        **normalized, **energie,
    )
    return "".join(content_parts), tool_calls, telemetry


def merge_load_time(telemetry: TelemetrySample, *, load_s: Optional[float],
                    warmup_s: Optional[float]) -> TelemetrySample:
    return replace(telemetry, load_s=load_s, warmup_s=warmup_s)
