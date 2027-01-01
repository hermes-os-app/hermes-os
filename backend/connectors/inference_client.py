"""The generic local-inference abstraction (migration §2/§3, then the
llama.cpp-primary/Ollama-fallback pass).

Before this, `task_executor.py`'s four production call sites each
constructed `OllamaClient` directly — the "several direct Ollama paths"
the migration cahier des charges asks to close. `build_inference_client`
is the single seam: every call site asks it for a client and gets back
something with `OllamaClient`'s exact async surface (chat / chat_stream /
chat_events / list_running_models / list_local_models / unload_model /
aclose), whichever engine is actually configured.

`InferenceClientProtocol` is structural (like `OllamaClientProtocol`
already was) — `LlamaCppClient` does not need to inherit from anything, it
only needs the right methods. This mirrors the existing pattern rather
than replacing it, so `OllamaClient` and its tests are untouched.

## llama.cpp primary, Ollama fallback

`local_inference_backend="llamacpp"` (the default) no longer means "only
llama.cpp" — it means `LocalInferenceClient` below, which routes **per
model** rather than per process: a tag present and available in
config/models.yaml's `llamacpp:` catalog goes to llama-server, everything
else (a tag with no llamacpp entry, or `available: false` — currently
just the embedding role) goes to Ollama, when `settings.ollama_fallback`
allows it (default True) and Ollama actually answers. A llama-server that
fails to *start* for an otherwise-catalogued tag falls back the same way,
on the same condition.

`local_inference_backend="ollama"` still means what it always did: force
pure Ollama, no llama.cpp involved at all. Tests and any deployment that
wants Ollama pinned keep that escape hatch.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from backend.connectors.ollama_client import StreamChunk
from backend.ral.capabilities import ChatResponse

logger = logging.getLogger("hermes_os.connectors.inference_client")


@runtime_checkable
class InferenceClientProtocol(Protocol):
    """What every local-inference client (Ollama, llama.cpp, the routed
    combination, or a fake) must satisfy for `task_executor.py` to run
    unmodified against it."""

    async def chat(
        self, messages: list[dict[str, Any]], *, model: str | None = None,
        num_ctx: int | None = None, think: bool | None = None,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
    ) -> ChatResponse: ...

    def chat_stream(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any,
    ) -> AsyncIterator[str]: ...

    def chat_events(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]: ...

    async def list_running_models(self) -> list[dict[str, Any]]: ...

    async def list_local_models(self) -> list[dict[str, Any]]: ...

    async def unload_model(self, model: str) -> None: ...

    async def aclose(self) -> None: ...


#: Absence d'Ollama constatée, par adresse, pour tout le processus. Gardée par
#: instance jusqu'au 2026-12-23 : chaque route qui construit son client repayait
#: les 0,5 s de la borne (`/runtime/resources/loaded-models`, 515 ms à chaque
#: lecture, pour une réponse de 28 octets).
_ABSENCES_OLLAMA: dict[str, float] = {}


class LocalInferenceClient:
    """Routes each call by model tag: llama.cpp when the tag is in its
    catalog and available, Ollama otherwise or on llama.cpp failure
    (subject to ``settings.ollama_fallback``).

    Both underlying clients are built lazily and only once — a deployment
    that never calls an Ollama-only tag (the common case, once the
    embedding role is the only one) never opens a connection to it.
    """

    def __init__(
        self, settings: Any, *, timeout: float,
        default_num_ctx: int | None = None, keep_alive: str | None = None,
        always_loaded_models: set[str] | None = None,
        llamacpp_client: Any = None, ollama_client: Any = None,
    ) -> None:
        """``llamacpp_client``/``ollama_client`` let a caller (tests) inject
        a fake instead of a real client — same pattern BenchmarkScheduler
        uses for its own ``chat``/``cloud_chat`` — rather than requiring
        monkeypatching the lazy imports inside this class.

        ``always_loaded_models`` only reaches the Ollama branch: it is
        Ollama's `keep_alive: -1` pin against idle eviction, and
        llama-server has no idle eviction to pin against in the first
        place — `LlamaServerManager` holds whatever it last loaded until a
        *different* tag is requested, indefinitely either way.
        """
        self._settings = settings
        self._timeout = timeout
        self._default_num_ctx = default_num_ctx
        self._keep_alive = keep_alive
        self._always_loaded_models = always_loaded_models
        self._llamacpp: Any = llamacpp_client
        self._ollama: Any = ollama_client
        self._ollama_injecte = ollama_client is not None

    def _llamacpp_client(self) -> Any:
        if self._llamacpp is None:
            from backend.connectors.llamacpp_client import LlamaCppClient

            self._llamacpp = LlamaCppClient(
                timeout=self._timeout,
                default_num_ctx=(
                    self._default_num_ctx if self._default_num_ctx is not None
                    else getattr(self._settings, "ollama_num_ctx", 8192)
                ),
            )
        return self._llamacpp

    def _ollama_client(self) -> Any:
        if self._ollama is None:
            from backend.connectors.ollama_client import OllamaClient

            self._ollama = OllamaClient(
                self._settings.ollama_api_url,
                keep_alive=self._keep_alive or getattr(self._settings, "ollama_keep_alive", "10m"),
                timeout=self._timeout,
                always_loaded_models=self._always_loaded_models,
                default_num_ctx=(
                    self._default_num_ctx if self._default_num_ctx is not None
                    else getattr(self._settings, "ollama_num_ctx", 8192)
                ),
            )
        return self._ollama

    def _catalogued(self, model: str | None) -> bool:
        if not model:
            return False
        from backend.runtime.llamacpp_catalog import list_catalog_tags

        return model in list_catalog_tags()

    @property
    def _fallback_allowed(self) -> bool:
        return bool(getattr(self._settings, "ollama_fallback", True))

    def _log_fallback(self, model: str | None, exc: Exception) -> None:
        logger.warning(
            "llama.cpp could not serve %r (%s: %s) — falling back to Ollama",
            model, type(exc).__name__, exc,
        )

    async def servir(self, model: str, num_ctx: int | None = None) -> str:
        """L'URL `/v1` où `model` est servi, pour un appelant qui parle au
        serveur lui-même (τ², Terminal-Bench). Seul llama.cpp a ce sens ici :
        sans repli vers Ollama, qui n'écoute pas sur Omarchy — un banc qui
        viserait un endpoint mort noterait des échecs de transport."""
        if not self._catalogued(model):
            raise LookupError(f"{model!r} n'est pas au catalogue llama.cpp")
        return await self._llamacpp_client().servir(model, num_ctx)

    # ── chat (non-streaming) ────────────────────────────────────────────

    async def chat(
        self, messages: list[dict[str, Any]], *, model: str | None = None,
        num_ctx: int | None = None, think: bool | None = None,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> ChatResponse:
        # Only the kwargs an actual caller set — not every field at its
        # None default — reach the underlying client. A fake without a
        # `**kwargs` catch-all (several exist in this codebase's own
        # tests) would otherwise break on a keyword no caller asked for.
        kwargs: dict[str, Any] = {}
        if num_ctx is not None:
            kwargs["num_ctx"] = num_ctx
        if think is not None:
            kwargs["think"] = think
        if reasoning_effort is not None:
            kwargs["reasoning_effort"] = reasoning_effort
        if reasoning_budget_tokens is not None:
            kwargs["reasoning_budget_tokens"] = reasoning_budget_tokens
        if not self._catalogued(model):
            return await self._ollama_client().chat(messages, model=model, **kwargs)
        # Seul llama.cpp impose une forme ; le repli vers Ollama s'en passe, l'appelant relit toujours la réponse.
        forme = {"schema": schema} if schema else {}

        from backend.connectors.llamacpp_client import LlamaCppUnavailableError

        try:
            return await self._llamacpp_client().chat(messages, model=model, **kwargs, **forme)
        except LlamaCppUnavailableError as exc:
            if not self._fallback_allowed:
                raise
            self._log_fallback(model, exc)
            from backend.connectors.ollama_client import OllamaUnavailableError

            try:
                return await self._ollama_client().chat(messages, model=model, **kwargs)
            except OllamaUnavailableError:
                # Ollama has nothing to offer either — the honest failure
                # is the primary (llama.cpp) one, not a second, unrelated
                # "Ollama unreachable" that hides what actually happened.
                raise exc from None

    # ── streaming ────────────────────────────────────────────────────────

    async def chat_stream(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any,
    ) -> AsyncIterator[str]:
        async for chunk in self.chat_events(model, messages, **kwargs):
            if chunk.kind == "content":
                yield chunk.text

    async def chat_events(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        if not self._catalogued(model):
            async for chunk in self._ollama_client().chat_events(model, messages, **kwargs):
                yield chunk
            return

        from backend.connectors.llamacpp_client import LlamaCppUnavailableError

        generator = self._llamacpp_client().chat_events(model, messages, **kwargs)
        try:
            first = await generator.__anext__()
        except StopAsyncIteration:
            return
        except LlamaCppUnavailableError as exc:
            if not self._fallback_allowed:
                raise
            self._log_fallback(model, exc)
            async for chunk in self._ollama_client().chat_events(model, messages, **kwargs):
                yield chunk
            return

        # A chunk already reached the caller: no more falling back is
        # possible without risking a duplicated answer (same rule
        # OllamaClient/LlamaCppClient apply to a mid-stream drop).
        yield first
        async for chunk in generator:
            yield chunk

    # ── catalogue / observation ─────────────────────────────────────────

    #: Borne d'une *lecture d'état* Ollama. Mesuré le 2026-09-27, Ollama
    #: absent de la machine : le refus de connexion est instantané, mais
    #: `OllamaClient` réessaie avec attente croissante — 1,5 s par lecture.
    #: Le chat en fait deux avant son premier jeton (`routing_decision`,
    #: `modeles_charges`) : ~3 s mortes par tour, pour apprendre deux fois
    #: la même absence. Un Ollama local sain répond à `/api/ps` en
    #: quelques millisecondes ; au-delà de cette borne, il ne compte pas.
    OBSERVATION_TIMEOUT_S = 0.5
    #: Une absence constatée vaut pour cette durée : ne pas repayer la
    #: borne à chaque tour. Ollama démarré après coup est revu au plus
    #: tard au bout de ce délai.
    OBSERVATION_ABSENCE_TTL_S = 60.0

    async def _observer_ollama(self, methode: str) -> list[dict[str, Any]]:
        """Une lecture d'état Ollama (modèles locaux ou résidents), bornée.
        Seulement l'observation : les appels d'inférence gardent leurs
        nouvelles tentatives, qui y ont un sens."""
        import asyncio
        import time

        if not self._fallback_allowed:
            return []
        # Un client fourni par l'appelant garde son constat pour lui : son absence ne dit rien du vrai service.
        adresse = "" if self._ollama_injecte else str(getattr(self._settings, "ollama_api_url", ""))
        absent_jusqu_a = _ABSENCES_OLLAMA.get(adresse, 0.0) if adresse else getattr(self, "_ollama_absent_jusqu_a", 0.0)
        if time.monotonic() < absent_jusqu_a:
            return []
        try:
            return list(await asyncio.wait_for(
                getattr(self._ollama_client(), methode)(),
                timeout=self.OBSERVATION_TIMEOUT_S))
        except Exception:
            logger.debug("Ollama %s indisponible", methode, exc_info=True)
            fin = time.monotonic() + self.OBSERVATION_ABSENCE_TTL_S
            if adresse:
                _ABSENCES_OLLAMA[adresse] = fin
            else:
                self._ollama_absent_jusqu_a = fin
            return []

    async def list_local_models(self) -> list[dict[str, Any]]:
        models = list(await self._llamacpp_client().list_local_models())
        return models + await self._observer_ollama("list_local_models")

    async def list_running_models(self) -> list[dict[str, Any]]:
        models = list(await self._llamacpp_client().list_running_models())
        return models + await self._observer_ollama("list_running_models")

    async def unload_model(self, model: str) -> None:
        if self._catalogued(model):
            await self._llamacpp_client().unload_model(model)
            return
        if self._fallback_allowed:
            await self._ollama_client().unload_model(model)

    async def aclose(self) -> None:
        if self._llamacpp is not None:
            await self._llamacpp.aclose()
        if self._ollama is not None:
            await self._ollama.aclose()


def resolved_backend_for(settings: Any, model: str | None) -> str:
    """Which engine will actually serve `model`, mirroring
    `LocalInferenceClient._catalogued`'s own per-tag routing exactly (same
    `list_catalog_tags()` check) — the single source of truth for "which
    backend served this", so admission bookkeeping and response metadata
    can never drift apart from each other or from the real routing
    decision. `settings.local_inference_backend == "ollama"` pins pure
    Ollama regardless of the catalog, same as `build_inference_client`.
    """
    backend = str(getattr(settings, "local_inference_backend", "llamacpp") or "llamacpp")
    if backend == "ollama":
        return "ollama"
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    return "llamacpp" if model and model in list_catalog_tags() else "ollama"


def build_inference_client(
    settings: Any,
    *,
    timeout: float,
    default_num_ctx: int | None = None,
    keep_alive: str | None = None,
    always_loaded_models: set[str] | None = None,
) -> InferenceClientProtocol:
    """Picks the local engine from `settings.local_inference_backend`
    (env `LOCAL_INFERENCE_BACKEND`, default `"llamacpp"`).

    `"llamacpp"` (the default) returns `LocalInferenceClient`: llama.cpp
    primary, Ollama fallback per model — see this module's docstring.
    `"ollama"` stays selectable to force pure Ollama with no llama.cpp
    involved at all, for a deployment or a test that wants that pinned.
    """
    backend = str(getattr(settings, "local_inference_backend", "llamacpp") or "llamacpp")
    if backend == "ollama":
        from backend.connectors.ollama_client import OllamaClient

        return OllamaClient(
            settings.ollama_api_url,
            keep_alive=keep_alive or getattr(settings, "ollama_keep_alive", "10m"),
            timeout=timeout,
            always_loaded_models=always_loaded_models,
            default_num_ctx=(
                default_num_ctx if default_num_ctx is not None
                else getattr(settings, "ollama_num_ctx", 8192)
            ),
        )

    return LocalInferenceClient(
        settings, timeout=timeout, default_num_ctx=default_num_ctx, keep_alive=keep_alive,
        always_loaded_models=always_loaded_models,
    )
