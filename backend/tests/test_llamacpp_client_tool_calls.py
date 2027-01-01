"""Tool round-trip through llama-server's `/v1` (incident 2026-09-26).

The Assistant chat showed `HTTPStatusError: 500 ... /v1/chat/completions`
on the second turn of any tool call served by llama.cpp. llama-server's log:
`Failed to parse messages: Missing tool call type: {"function":{"name":
"omarchy_plugin_inventory","arguments":{}}}`. `BaseAgent._stream_with_tools`
feeds the model's tool call back in Ollama's native shape (no `type`, no
`id`, `arguments` as an object, tool result keyed by `tool_name`) — right
for Ollama, rejected by the OpenAI-compatible endpoint. Reproduced against
the live server: that shape → 500, the shape below → 200.
"""
from __future__ import annotations

import json

from backend.connectors.llamacpp_client import _to_openai_messages


def _ollama_round() -> list[dict]:
    return [
        {"role": "user", "content": "Liste mes plugins."},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "omarchy_plugin_inventory", "arguments": {}}},
            {"function": {"name": "web_search", "arguments": {"query": "hyprland"}}},
        ]},
        {"role": "tool", "content": "[]", "tool_name": "omarchy_plugin_inventory"},
        {"role": "tool", "content": "résultats", "tool_name": "web_search"},
    ]


def test_assistant_tool_calls_get_type_id_and_string_arguments():
    converted = _to_openai_messages(_ollama_round())
    calls = converted[1]["tool_calls"]
    assert [c["type"] for c in calls] == ["function", "function"]
    assert all(c["id"] for c in calls)
    assert len({c["id"] for c in calls}) == 2
    assert calls[0]["function"]["arguments"] == "{}"
    assert json.loads(calls[1]["function"]["arguments"]) == {"query": "hyprland"}


def test_tool_results_are_linked_to_their_call_by_id():
    converted = _to_openai_messages(_ollama_round())
    ids = [c["id"] for c in converted[1]["tool_calls"]]
    assert [m["tool_call_id"] for m in converted[2:]] == ids
    assert [m["name"] for m in converted[2:]] == ["omarchy_plugin_inventory", "web_search"]
    assert all("tool_name" not in m for m in converted[2:])


def test_an_existing_id_and_string_arguments_are_kept_as_is():
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_abc", "type": "function",
             "function": {"name": "f", "arguments": '{"a": 1}'}},
        ]},
        {"role": "tool", "content": "ok", "tool_name": "f"},
    ]
    converted = _to_openai_messages(messages)
    assert converted[0]["tool_calls"][0]["id"] == "call_abc"
    assert converted[0]["tool_calls"][0]["function"]["arguments"] == '{"a": 1}'
    assert converted[1]["tool_call_id"] == "call_abc"


def test_the_callers_messages_are_not_mutated():
    """The same `working_messages` list is re-sent on every round and may
    fall back to Ollama — which needs the native shape back."""
    original = _ollama_round()
    snapshot = json.dumps(original)
    _to_openai_messages(original)
    assert json.dumps(original) == snapshot


def test_plain_messages_are_unchanged():
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    assert _to_openai_messages(messages) == messages


async def test_a_server_error_carries_llama_servers_own_reason(monkeypatch):
    """The chat only ever showed "500 Internal Server Error"; the reason
    ("Missing tool call type") sat unread in the response body."""
    import httpx
    import pytest

    from backend.connectors.llamacpp_client import LlamaCppClient
    from backend.tests.test_usage_telemetry import _FakeManager

    monkeypatch.setattr(
        "backend.connectors.llamacpp_client.resolve_profile", lambda model, ctx: object())
    client = LlamaCppClient(manager=_FakeManager())
    body = {"error": {"code": 500, "message": "Failed to parse messages: Missing tool call type",
                      "type": "server_error"}}
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, json=body)))

    with pytest.raises(httpx.HTTPStatusError) as info:
        async for _ in client.chat_events("ornith", [{"role": "user", "content": "x"}]):
            pass
    assert "Missing tool call type" in str(info.value)
    assert info.value.response.status_code == 500
