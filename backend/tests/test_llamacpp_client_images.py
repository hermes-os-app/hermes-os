"""`_to_openai_messages` in `backend/connectors/llamacpp_client.py`.

Regression for a real bug found via a live VISION benchmark run
(bench_e54263e2d3ef, 2026-09-24): every task scored 0.0 with the model's
own raw output reading "I cannot see any image." `chat_events` forwarded
`messages` straight to llama-server's `/v1/chat/completions` with the
shared `{"role", "content", "images": [b64]}` convention (Ollama's own
shape) untouched — llama-server's OpenAI-compatible endpoint has no
`images` field, so the bytes were silently dropped and the model was
telling the truth. `prompt_tokens` on that run was 26: no image ever
crossed the wire.
"""
from __future__ import annotations

from backend.connectors.llamacpp_client import _to_openai_messages


def test_images_become_openai_image_url_parts():
    messages = [{"role": "user", "content": "How many red circles?", "images": ["QUJD"]}]

    converted = _to_openai_messages(messages)

    assert "images" not in converted[0]
    assert converted[0]["content"] == [
        {"type": "text", "text": "How many red circles?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
    ]


def test_message_without_images_passes_through_unchanged():
    messages = [{"role": "user", "content": "plain text"}]

    converted = _to_openai_messages(messages)

    assert converted == messages


def test_multiple_images_each_become_their_own_part():
    messages = [{"role": "user", "content": "compare these", "images": ["QQ==", "Qg=="]}]

    converted = _to_openai_messages(messages)

    parts = converted[0]["content"]
    assert parts[0] == {"type": "text", "text": "compare these"}
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,QQ=="
    assert parts[2]["image_url"]["url"] == "data:image/png;base64,Qg=="


def test_empty_text_with_image_omits_text_part():
    messages = [{"role": "user", "content": "", "images": ["QUJD"]}]

    converted = _to_openai_messages(messages)

    assert converted[0]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
    ]
