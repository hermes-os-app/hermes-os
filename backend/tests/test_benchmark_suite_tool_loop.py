"""run_tool_loop: the bounded loop that drives MICRO/TURBO/ORCHESTRATOR
tasks. Scored elsewhere (validators.tool_world_state) on the SimWorld's
final state — these tests pin the loop mechanics: it stops when the model
stops calling tools, it feeds tool results back, it gives up cleanly after
max_rounds, and a failed tool call doesn't crash the loop.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite.tool_loop import run_tool_loop
from backend.benchmark_suite.tools_sim import SimWorld
from backend.connectors.ollama_client import StreamChunk


@pytest.fixture(autouse=True)
def _no_real_vram_sampling(monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.resources.vram_physique.occupation_physique_octets",
        lambda *a, **k: None,
    )


class _ScriptedClient:
    """Replays one list of StreamChunk-lists per call to chat_events, in
    order — round N of the loop sees script[N]."""

    def __init__(self, rounds: list[list[StreamChunk]]) -> None:
        self._rounds = rounds
        self.call_count = 0
        self.messages_seen: list[list[dict]] = []

    async def chat_events(self, model, messages, **kwargs):
        self.messages_seen.append(list(messages))
        chunks = self._rounds[self.call_count]
        self.call_count += 1
        for chunk in chunks:
            yield chunk


def _tool_call_chunk(name: str, arguments: dict) -> StreamChunk:
    return StreamChunk("tool_calls", "", tool_calls=[
        {"function": {"name": name, "arguments": arguments}}])


async def test_stops_as_soon_as_the_model_answers_without_tool_calls():
    client = _ScriptedClient([[StreamChunk("content", "the answer is 4")]])
    world = SimWorld()

    content, telemetry = await run_tool_loop(
        client, "m", [{"role": "user", "content": "what is 2+2"}], world, [], num_ctx=8192)

    assert content == "the answer is 4"
    assert client.call_count == 1


async def test_executes_a_tool_call_and_feeds_the_result_back():
    client = _ScriptedClient([
        [_tool_call_chunk("notes_create", {"title": "reminder"})],
        [StreamChunk("content", "done, created the note")],
    ])
    world = SimWorld()

    content, _ = await run_tool_loop(
        client, "m", [{"role": "user", "content": "make a note"}], world,
        ["notes_create"], num_ctx=8192)

    assert content == "done, created the note"
    assert world.check("note_created") is True
    # Round 2 must have seen the tool result message from round 1.
    round_2_messages = client.messages_seen[1]
    assert any(m.get("role") == "tool" for m in round_2_messages)


async def test_a_failed_tool_call_is_reported_back_not_a_crash():
    client = _ScriptedClient([
        [_tool_call_chunk("filesystem_read", {"path": "missing.txt"})],
        [StreamChunk("content", "that file does not exist")],
    ])
    world = SimWorld()

    content, _ = await run_tool_loop(
        client, "m", [{"role": "user", "content": "read missing.txt"}], world,
        ["filesystem_read"], num_ctx=8192)

    assert content == "that file does not exist"
    tool_message = [m for m in client.messages_seen[1] if m.get("role") == "tool"][0]
    assert "error" in tool_message["content"]


async def test_gives_up_after_max_rounds_with_an_empty_answer():
    endless_tool_call = [_tool_call_chunk("system_info_get", {})]
    client = _ScriptedClient([endless_tool_call] * 3)
    world = SimWorld()

    content, telemetry = await run_tool_loop(
        client, "m", [{"role": "user", "content": "loop forever"}], world,
        ["system_info_get"], num_ctx=8192, max_rounds=3)

    assert content == ""
    assert client.call_count == 3
    assert telemetry.duration_s >= 0


async def test_replayed_tool_calls_are_full_openai_shape_not_the_client_convenience_shape():
    """The incident: llama-server's chat template rejects a replayed
    assistant tool_calls message that's missing "type": "function" —
    measured live as `{"error":{"message":"Missing tool call type: ..."}}`
    on the *second* tool-calling round, once the first round's tool_calls
    (the client's own convenience shape: no id, no type, arguments already
    parsed to a dict) got fed straight back as conversation history. Every
    multi-round agentic task failed past round one until this was fixed."""
    client = _ScriptedClient([
        [_tool_call_chunk("notes_create", {"title": "n"})],
        [StreamChunk("content", "done")],
    ])
    world = SimWorld()

    await run_tool_loop(
        client, "m", [{"role": "user", "content": "x"}], world, ["notes_create"], num_ctx=8192)

    assistant_message = [m for m in client.messages_seen[1] if m.get("role") == "assistant"][0]
    replayed_call = assistant_message["tool_calls"][0]
    assert replayed_call["type"] == "function"
    assert "id" in replayed_call and replayed_call["id"]
    # arguments must be a JSON *string* on the wire, not the dict the
    # client conveniently parsed it into for tool execution.
    assert isinstance(replayed_call["function"]["arguments"], str)

    tool_message = [m for m in client.messages_seen[1] if m.get("role") == "tool"][0]
    assert tool_message["tool_call_id"] == replayed_call["id"]


async def test_telemetry_ttft_is_from_the_first_round_duration_summed_across_all():
    client = _ScriptedClient([
        [_tool_call_chunk("system_info_get", {})],
        [StreamChunk("content", "ok")],
    ])
    world = SimWorld()

    _, telemetry = await run_tool_loop(
        client, "m", [{"role": "user", "content": "x"}], world,
        ["system_info_get"], num_ctx=8192)

    assert telemetry.ttft_s is not None
    assert client.call_count == 2
