"""Hermes llama.cpp runtime adapter — the RAL-level counterpart of
`hermes_ollama.py`, for the same reason that one exists: a concrete
`RuntimeInterface` implementation testable without a live server, via
dependency-injected `LlamaCppClient`.

As of this migration pass, the RAL runtime registry this adapter plugs
into is not the production chat path — `backend/ral/model_router.py`'s own
docstring documents that `backend.ral.arbitrage.arbitrer`, called from
`RealTaskExecutor.execute()`, is the real authority, and
`RealTaskExecutor` talks to `build_inference_client()` directly (see
`backend/connectors/inference_client.py`). This adapter exists so the RAL
abstraction is complete for whichever caller does go through
`RuntimeRegistry`/`RuntimeFactory`, and so it is not the case that only
Ollama has one.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from backend.connectors.llamacpp_client import LlamaCppClient
from backend.ral.capabilities import CapabilityInterface, ChatResponse
from backend.ral.event_bus import EventBusInterface, Topic
from backend.ral.runtime import CapabilitySet, RuntimeStatus
from backend.ral.runtime_config import RuntimeConfig

logger = logging.getLogger(__name__)


class HermesLlamaCppChatCapability:
    name = "chat"

    def __init__(self, client: LlamaCppClient, config: RuntimeConfig) -> None:
        self._client = client
        self._config = config

    async def chat(
        self, messages: list[dict[str, Any]], *, runtime_ctx: dict[str, Any] | None = None,
    ) -> ChatResponse:
        model = self._config.model
        if runtime_ctx and "model" in runtime_ctx:
            model = runtime_ctx["model"]
        return await self._client.chat(messages, model=model)


class HermesLlamaCppChatStreamCapability:
    name = "chat_stream"

    def __init__(self, client: LlamaCppClient, config: RuntimeConfig) -> None:
        self._client = client
        self._config = config

    async def chat_stream(
        self, messages: list[dict[str, Any]], *, runtime_ctx: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        model = self._config.model
        if runtime_ctx and "model" in runtime_ctx:
            model = runtime_ctx["model"]
        async for token in self._client.chat_stream(model, messages):
            yield token


class HermesLlamaCppRuntime:
    """Concrete runtime adapter wrapping a llama-server-backed endpoint."""

    name = "hermes-llamacpp"
    version = "0.1.0"

    def __init__(
        self,
        config: RuntimeConfig,
        llamacpp_client: LlamaCppClient,
        event_bus: EventBusInterface | None = None,
    ) -> None:
        self._config = config
        self._client = llamacpp_client
        self._bus: EventBusInterface | None = event_bus
        self._status: RuntimeStatus = RuntimeStatus.STOPPED

        self._chat = HermesLlamaCppChatCapability(client=llamacpp_client, config=config)
        self._chat_stream = HermesLlamaCppChatStreamCapability(
            client=llamacpp_client, config=config
        )
        self._capabilities = CapabilitySet(available=frozenset({"chat", "chat_stream"}))

    @property
    def capabilities(self) -> CapabilitySet:
        return self._capabilities

    @property
    def status(self) -> RuntimeStatus:
        return self._status

    async def start(self) -> None:
        """Verifies llama-server is actually reachable before declaring
        STARTED — same discipline as `HermesOllamaRuntime.start()` (HOS-072):
        a runtime must never report "available" just because its class
        exists. Never raises: an unreachable/not-yet-started server at boot
        must produce ERROR, not crash app startup."""
        try:
            healthy = await self._client.health()
        except Exception as exc:
            healthy = False
            logger.warning("HermesLlamaCppRuntime health check raised: %s", exc)

        if not healthy:
            self._status = RuntimeStatus.ERROR
            if self._bus is not None:
                self._bus.publish(
                    Topic.RUNTIME_HEALTH,
                    payload={"runtime": "hermes-llamacpp", "status": "error"},
                )
            return

        self._status = RuntimeStatus.STARTED
        if self._bus is not None:
            self._bus.publish(
                Topic.RUNTIME_STARTED,
                payload={"runtime": "hermes-llamacpp", "version": "0.1.0"},
            )
        logger.info("HermesLlamaCppRuntime started (model=%s)", self._config.model)

    async def stop(self) -> None:
        self._status = RuntimeStatus.STOPPED
        if self._bus is not None:
            self._bus.publish(
                Topic.RUNTIME_STOPPED,
                payload={"runtime": "hermes-llamacpp", "version": "0.1.0"},
            )
        logger.info("HermesLlamaCppRuntime stopped")

    def get(self, capability_name: str) -> CapabilityInterface | None:
        if capability_name == "chat":
            return self._chat
        if capability_name == "chat_stream":
            return self._chat_stream
        return None
