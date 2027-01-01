"""A bounded tool-calling loop against a SimWorld — what drives the
MICRO/TURBO/ORCHESTRATOR batteries' agentic tasks.

Deliberately built directly on `telemetry.measured_call` rather than
reusing Hermes Agent or `task_executor.py`'s own tool loop: a benchmark
run is not a mission (see CLAUDE.md's "la règle qui prime sur tout" —
Hermes Agent is the one brain on a mission's path), and this loop's tools
are simulated and deterministic on purpose, not the real workspace/
verification tools a mission would reach for.
"""
from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Optional

from backend.benchmark_suite.schema import TelemetrySample
from backend.benchmark_suite.telemetry import measured_call
from backend.benchmark_suite.tools_sim import SimWorld, ToolExecutionError, execute_tool, tool_schemas

#: Generous enough for a real multi-step plan (search, then two writes,
#: then verify), tight enough that a model stuck calling tools forever
#: still finishes a task in bounded time.
MAX_ROUNDS = 8


def rejouables(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les appels d'outil au format OpenAI complet (id, type="function",
    arguments en *chaîne* JSON) — voir le commentaire de `run_tool_loop`
    sur « Missing tool call type ». Partagé avec les suites reconnues
    (§9.3 A-4), qui rejouent la même conversation."""
    rejoues = []
    for idx, call in enumerate(tool_calls):
        fn = call.get("function") or {}
        arguments = fn.get("arguments")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments or {})
        rejoues.append({
            "id": call.get("id") or f"call_{idx}",
            "type": "function",
            "function": {"name": fn.get("name") or "", "arguments": arguments},
        })
    return rejoues


async def run_tool_loop(
    client: Any, model: str, messages: list[dict[str, Any]], world: SimWorld,
    tool_names: Optional[list[str]], *, num_ctx: int, think: Optional[bool] = None,
    max_rounds: int = MAX_ROUNDS,
    temperature: float = 0.0, top_p: Optional[float] = None,
    max_tokens: Optional[int] = None,
    reasoning_effort: Optional[str] = None,
    reasoning_budget_tokens: Optional[int] = None,
) -> tuple[str, TelemetrySample]:
    """Runs up to `max_rounds` of (model call -> execute any tool calls ->
    feed results back) until the model answers with no more tool calls.
    Returns (final content, telemetry summed across every round — total
    duration, TTFT of the first round, tokens/VRAM peak of the last).

    A model that never stops calling tools returns "" as its content: an
    empty answer is the honest report of what happened, not a fabricated
    one synthesized from the tool log.
    """
    schemas = tool_schemas(tool_names) if tool_names else None
    working = list(messages)
    total_duration = 0.0
    ttft: Optional[float] = None
    last_telemetry: Optional[TelemetrySample] = None
    total_reasoning_chars = 0
    any_budget_exhausted: Optional[bool] = None

    def _accumulate(telemetry: TelemetrySample) -> None:
        nonlocal total_reasoning_chars, any_budget_exhausted
        if telemetry.reasoning_chars:
            total_reasoning_chars += telemetry.reasoning_chars
        if telemetry.reasoning_budget_exhausted is not None:
            any_budget_exhausted = any_budget_exhausted or telemetry.reasoning_budget_exhausted

    for _round in range(max_rounds):
        content, tool_calls, telemetry = await measured_call(
            client, model, working, num_ctx=num_ctx, think=think, tools=schemas,
            temperature=temperature, top_p=top_p,
            max_tokens=max_tokens, reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        )
        total_duration += telemetry.duration_s
        if ttft is None:
            ttft = telemetry.ttft_s
        last_telemetry = telemetry
        _accumulate(telemetry)

        if not tool_calls:
            return content, replace(
                telemetry, duration_s=total_duration, ttft_s=ttft,
                reasoning_chars=total_reasoning_chars or None,
                reasoning_budget_exhausted=any_budget_exhausted,
            )

        # Re-shaped to the full OpenAI wire format (id, type="function",
        # arguments as a JSON *string*) before going back into the
        # conversation: llama-server's chat template parses this same
        # message on the next round and rejects anything short of that
        # shape ("Missing tool call type") — confirmed live, this failed
        # every task past the first tool-calling round until fixed. Both
        # clients' own tool_calls output (StreamChunk) is a convenience
        # shape (arguments already parsed to a dict, no id/type) that was
        # never meant to be replayed verbatim.
        replay_calls = rejouables(tool_calls)
        working.append({"role": "assistant", "content": content, "tool_calls": replay_calls})

        for call, replay_call in zip(tool_calls, replay_calls):
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            arguments = fn.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments) if arguments else {}
                except json.JSONDecodeError:
                    arguments = {}
            arguments = arguments or {}
            try:
                result = execute_tool(world, name, arguments)
                tool_content = json.dumps(result, default=str)
            except ToolExecutionError as exc:
                tool_content = json.dumps({"error": str(exc)})
            # tool_call_id matches the id just assigned above — required
            # for llama-server to correlate this result with its call.
            working.append({
                "role": "tool", "name": name, "content": tool_content,
                "tool_call_id": replay_call["id"],
            })

    final = last_telemetry or TelemetrySample()
    return "", replace(
        final, duration_s=total_duration, ttft_s=ttft,
        reasoning_chars=total_reasoning_chars or None,
        reasoning_budget_exhausted=any_budget_exhausted,
    )
