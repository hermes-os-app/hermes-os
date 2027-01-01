"""HermesOcrAgent — G-46 (2/2). Same shape as test_hermes_eyes_agent.py:
images travel on the user message's `images` field, task_type routes
through config/models.yaml's `ocr` role."""
from __future__ import annotations

import pytest

from backend.agents.ocr import HermesOcrAgent
from backend.core.router import ModelRouter

_FAKE_IMAGE = "aGVsbG8="  # base64 for "hello", content doesn't matter here


@pytest.mark.asyncio
async def test_extract_attaches_images_to_user_message(fake_ollama_client, models_config):
    router = ModelRouter(models_config)
    ocr = HermesOcrAgent(fake_ollama_client, router, models_config)

    decision, stream = await ocr.extract(
        [_FAKE_IMAGE], prompt="Transcribe this page.", context="A scanned invoice."
    )
    [_chunk async for _chunk in stream]  # chat_stream is a lazy async generator

    assert decision.task_type == "ocr"

    system_prompt = fake_ollama_client.last_chat_call["messages"][0]["content"]
    assert "A scanned invoice." in system_prompt

    user_message = fake_ollama_client.last_chat_call["messages"][1]
    assert user_message["content"] == "Transcribe this page."
    assert user_message["images"] == [_FAKE_IMAGE]


@pytest.mark.asyncio
async def test_extract_uses_default_prompt_and_no_context_section(fake_ollama_client, models_config):
    router = ModelRouter(models_config)
    ocr = HermesOcrAgent(fake_ollama_client, router, models_config)

    _decision, stream = await ocr.extract([_FAKE_IMAGE])
    [_chunk async for _chunk in stream]  # chat_stream is a lazy async generator

    system_prompt = fake_ollama_client.last_chat_call["messages"][0]["content"]
    assert "Background context" not in system_prompt

    user_message = fake_ollama_client.last_chat_call["messages"][1]
    assert "Extract all text from this image verbatim" in user_message["content"]


@pytest.mark.asyncio
async def test_extract_with_no_images_raises(fake_ollama_client, models_config):
    router = ModelRouter(models_config)
    ocr = HermesOcrAgent(fake_ollama_client, router, models_config)

    with pytest.raises(ValueError):
        await ocr.extract([])
