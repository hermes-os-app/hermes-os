"""HTTP client for the llama-server process `LlamaServerManager` owns.

Same async surface as `OllamaClient` (chat / chat_stream / chat_events /
list_running_models / list_local_models / unload_model / aclose) so
`task_executor.py`'s call sites work against it unmodified — see
`backend.connectors.inference_client.build_inference_client`.

Talks to llama-server's OpenAI-compatible `/v1/chat/completions`. Streamed
tool calls arrive as OpenAI does it: fragments keyed by `index`, with
`function.arguments` built up one partial JSON-string chunk at a time —
unlike Ollama, which emits one complete `tool_calls` list per chunk. This
client accumulates fragments internally and only yields a `StreamChunk`
once a tool call is complete, so callers see the same shape Ollama already
gave them (HOS-005's `StreamChunk` contract, byte for byte).
"""
from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx

from backend.connectors.balise_de_pensee import SansBalise
from backend.connectors.ollama_client import StreamChunk
from backend.ral.capabilities import ChatResponse
from backend.runtime.llamacpp_catalog import resolve_profile
from backend.runtime.reglages_modele import sans_reflexion
from backend.runtime.llamacpp_server import LlamaServerManager, get_llamacpp_server_manager

logger = logging.getLogger(__name__)

_CONNECTION_ERRORS = (
    httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
    httpx.RemoteProtocolError, httpx.PoolTimeout,
)


def _to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the shared `{"role", "content", "images": [b64]}` convention
    (Ollama's own shape) into OpenAI multipart `content` parts llama-server's
    `/v1/chat/completions` expects. Messages without an `images` key pass
    through unchanged so this stays a no-op for every non-vision call site.
    """
    converted = []
    # Tool results follow their assistant turn in call order; OpenAI links
    # them by `tool_call_id`, Ollama by position. Queue the ids of the last
    # assistant turn and hand them out in order.
    pending_ids: list[str] = []
    call_counter = 0
    for msg in messages:
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            # Ollama's native shape (no `type`, no `id`, `arguments` as an
            # object) makes llama-server's /v1 answer 500 "Missing tool
            # call type" — incident 2026-09-26, the Assistant's second
            # turn after any tool call. Rebuilt, never mutated in place:
            # the caller re-sends the same list and may fall back to Ollama.
            calls = []
            pending_ids = []
            for call in msg["tool_calls"]:
                fn = call.get("function") or {}
                args = fn.get("arguments")
                call_id = call.get("id") or f"call_{call_counter}"
                call_counter += 1
                pending_ids.append(call_id)
                calls.append({
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": fn.get("name", ""),
                        "arguments": args if isinstance(args, str) else json.dumps(args or {}),
                    },
                })
            converted.append({**msg, "tool_calls": calls})
            continue
        if msg.get("role") == "tool" and "tool_call_id" not in msg:
            new_msg = {k: v for k, v in msg.items() if k != "tool_name"}
            if msg.get("tool_name"):
                new_msg["name"] = msg["tool_name"]
            if pending_ids:
                new_msg["tool_call_id"] = pending_ids.pop(0)
            converted.append(new_msg)
            continue
        images = msg.get("images")
        if not images:
            converted.append(msg)
            continue
        parts: list[dict[str, Any]] = []
        text = msg.get("content") or ""
        if text:
            parts.append({"type": "text", "text": text})
        for img_b64 in images:
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{img_b64}"},
            })
        new_msg = {k: v for k, v in msg.items() if k != "images"}
        new_msg["content"] = parts
        converted.append(new_msg)
    return converted


def format_impose(schema: dict[str, Any] | None) -> dict[str, Any]:
    """De quoi obliger `llama-server` à n'écrire que ce JSON (grammaire). `{}` sans schéma.

    Un modèle à qui on demande du JSON en écrit souvent autour, ou oublie un guillemet : la réponse était jetée et le travail perdu
    sans bruit (contradictions du 2026-11-14). Strata n'a pas de grammaire : il relit et rend une erreur. On ne lui impose donc rien,
    et les lecteurs tolérants restent."""
    return {"response_format": {"type": "json_schema", "json_schema": {"name": "reponse", "schema": schema}}} if schema else {}


class LlamaCppUnavailableError(RuntimeError):
    """llama-server could not be started, or an established stream dropped."""


#: Injected as `reasoning_budget_message` whenever a finite reasoning
#: budget is requested, purely so `chat_events` can detect — by checking
#: for this exact marker in the reasoning trace — whether the budget was
#: actually exhausted. llama-server injects this text verbatim before the
#: end-of-thinking tag when the model runs out of budget (see --help:
#: "message injected before the end-of-thinking tag when reasoning budget
#: is exhausted"); a real signal, never inferred from duration alone.
REASONING_BUDGET_EXHAUSTED_MARKER = "[[HERMES_REASONING_BUDGET_EXHAUSTED]]"


def champs_de_raisonnement(*, think: bool | None = None,
                           reasoning_effort: str | None = None,
                           reasoning_budget_tokens: int | None = None) -> dict[str, Any]:
    """Les champs de requête llama-server qui portent un réglage de
    raisonnement. Une seule écriture pour le chemin direct et pour le relais
    de Hermes Agent (`backend/runtime/relais_agent.py`) : deux encodages du
    même réglage finiraient par diverger, et le même modèle raisonnerait
    alors différemment selon le chemin."""
    champs: dict[str, Any] = {}
    if think is not None:
        # Best-effort: llama.cpp forwards unknown chat_template_kwargs
        # straight to the model's Jinja template, and `enable_thinking`
        # is the key Qwen-family templates check. A template that
        # doesn't recognize it just ignores it — no error, no
        # guarantee this actually suppresses thinking on every model.
        champs["chat_template_kwargs"] = {"enable_thinking": bool(think)}
    if reasoning_effort and think is not False:
        # Un niveau à côté d'une réflexion coupée est une contradiction que le gabarit de Qwen4 refuse.
        # Empty/None both omit the field, matching server-common.cpp's
        # own "only touch chat_template_kwargs if non-empty" check —
        # an empty string here would not mean the same thing as absent.
        champs["reasoning_effort"] = reasoning_effort
    if reasoning_budget_tokens is not None:
        champs["reasoning_budget_tokens"] = reasoning_budget_tokens
        if reasoning_budget_tokens > 0:
            # Only meaningful for a finite budget: -1 (unrestricted) or
            # 0 (no thinking) never exhausts, so there's nothing to
            # detect for either.
            champs["reasoning_budget_message"] = REASONING_BUDGET_EXHAUSTED_MARKER
    return champs


class LlamaCppClient:
    """Real implementation, talking to a llama-server this client starts
    or reuses through a shared `LlamaServerManager`."""

    def __init__(
        self,
        *,
        timeout: float = 120.0,
        default_num_ctx: int = 8192,
        manager: LlamaServerManager | None = None,
        profile_resolver: Callable[[str, int | None], object] | None = None,
        **_ignored: Any,
    ) -> None:
        # **_ignored absorbs OllamaClient-only kwargs (e.g. keep_alive):
        # llama-server has no per-model TTL, and both clients are built
        # from the same call sites in task_executor.py.
        self._timeout = timeout
        self._default_num_ctx = default_num_ctx
        self._manager = manager or get_llamacpp_server_manager()
        # Every production call site leaves this as the module-level
        # `resolve_profile` (config/models.yaml's shared catalog) — this
        # override exists solely for a model served by an isolated,
        # non-shared llama-server (e.g. a separate binary/build for one
        # model only, per CLAUDE.md's isolation rule for the PrismML fork
        # used to benchmark Bonsai2), whose tag deliberately has no entry
        # in the shared catalog and must never gain one just to be
        # callable — doing so would route it through the shared binary.
        self._resolve_profile = profile_resolver or resolve_profile
        self._client = httpx.AsyncClient(timeout=timeout)

    async def _ensure_server(self, model: str, num_ctx: int | None) -> str:
        profile = self._resolve_profile(model, num_ctx or self._default_num_ctx)
        try:
            await self._manager.ensure(profile)
        except Exception as exc:
            raise LlamaCppUnavailableError(
                f"llama-server could not serve {model!r}: {exc}"
            ) from exc
        return self._manager.base_url

    async def servir(self, model: str, num_ctx: int | None = None) -> str:
        """Met `model` en service et rend l'URL `/v1` à donner à Hermes Agent.

        L'agent appelle llama-server lui-même, par son endpoint
        OpenAI-compatible : aucun `chat_events` ne passe par ce client, donc
        rien ne démarrait le bon profil. Le mode jetable visait par défaut
        `127.0.0.1:11434/v1`, où rien n'écoute sur Omarchy (2026-09-29).
        Le bascule se fait sous bail, comme toute inférence : celui de la
        mission s'il est porté, sinon un bail implicite compté."""
        from backend.runtime.execution_lease import bail_courant

        # La fenêtre du bail porté, pas le défaut du client (8192) : l'agent
        # a besoin de ~64k pour ses schémas d'outils, et un autre contexte
        # serait un autre profil — donc une bascule refusée sous le bail.
        bail = bail_courant()
        contexte = (
            (bail.served_context or bail.num_ctx)
            if bail is not None and bail.model == model else None) or num_ctx
        async with self._sous_bail(model, contexte, "hermes_agent"):
            profile = self._resolve_profile(model, contexte)
            try:
                await self._manager.ensure(profile)
            except Exception as exc:
                raise LlamaCppUnavailableError(
                    f"llama-server could not serve {model!r}: {exc}"
                ) from exc
        return f"{self._manager.base_url}/v1"

    async def chat(
        self, messages: list[dict[str, Any]], *, model: str | None = None,
        num_ctx: int | None = None, think: bool | None = None,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> ChatResponse:
        used_model = model or "default"
        tokens: list[str] = []
        usage: dict[str, Any] | None = None
        async for chunk in self.chat_events(
            used_model, messages, num_ctx=num_ctx, think=think,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
            **({"schema": schema} if schema else {}),
        ):
            if chunk.kind == "content":
                tokens.append(chunk.text)
            elif chunk.kind == "usage":
                usage = chunk.data
        metadata: dict[str, Any] = {
            "model": used_model, "provider": "llamacpp", "fournisseur": "local",
        }
        if usage:
            metadata["usage"] = usage
        return ChatResponse(content="".join(tokens), metadata=metadata)

    async def chat_stream(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any,
    ) -> AsyncIterator[str]:
        async for chunk in self.chat_events(model, messages, **kwargs):
            if chunk.kind == "content":
                yield chunk.text

    def _sous_bail(self, model: str, num_ctx: int | None, source: str):
        """§9.1 : aucune inférence sur le llama-server partagé sans bail —
        c'est ici que le processus bascule de modèle, donc ici qu'un bail
        vivant doit pouvoir l'empêcher. Un serveur isolé (manager injecté,
        banc d'un fork) n'est pas celui que l'ordonnanceur arbitre."""
        from contextlib import nullcontext

        from backend.runtime.execution_lease import sous_bail

        if self._manager is not get_llamacpp_server_manager():
            return nullcontext()
        return sous_bail(model, num_ctx=num_ctx or self._default_num_ctx,
                         source=source, runtime_id="llamacpp")

    async def chat_events(
        self,
        model: str,
        messages: list[dict[str, Any]],
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        async with self._sous_bail(model, kwargs.get("num_ctx"), "llamacpp_client"):
            filtre = SansBalise()
            async for chunk in self._chat_events(model, messages, **kwargs):
                if chunk.kind == "content":
                    texte = filtre.passer(chunk.text)
                elif chunk.kind == "thinking":
                    texte = ""
                else:
                    texte = filtre.finir()
                if texte:
                    yield StreamChunk("content", texte)
                if chunk.kind != "content":
                    yield chunk
            reste = filtre.finir()
            if reste:
                yield StreamChunk("content", reste)

    async def _chat_events(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        top_p: float | None = None,
        num_ctx: int | None = None,
        think: bool | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        base_url = await self._ensure_server(model, num_ctx)

        payload: dict[str, Any] = {
            "model": model, "messages": _to_openai_messages(messages), "stream": True,
            # llama-server's OpenAI-compatible endpoint has honoured this
            # since it adopted the spec's stream_options field: it appends
            # one extra SSE event, after the finish_reason chunk and before
            # [DONE], carrying `usage` with empty `choices` — same shape
            # OpenAI itself uses. Without it, streamed llama.cpp calls
            # report no token counts at all, unlike Ollama's non-streamed
            # done chunk (see StreamChunk's "usage" kind).
            "stream_options": {"include_usage": True},
        }
        if schema and not resolve_profile(model, num_ctx).lanceur:
            payload.update(format_impose(schema))
        if temperature is not None:
            payload["temperature"] = temperature
        if top_p is not None:
            payload["top_p"] = top_p
        if think is False and temperature is None:
            # Les défauts du serveur sont ceux de la réflexion : la fiche en donne d'autres quand elle est coupée.
            payload.update(sans_reflexion(model, contraint=bool(schema)))
        if tools:
            payload["tools"] = tools
        if max_tokens is not None:
            # "max_tokens" is a documented alias for llama-server's native
            # n_predict (server-schema.cpp), never previously sent here —
            # every call before this went out with no cap at all, bounded
            # only by the caller's own wall-clock timeout.
            payload["max_tokens"] = max_tokens
        payload.update(champs_de_raisonnement(
            think=think, reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens))

        started = False
        last_finish_reason: str | None = None
        reasoning_chars = 0
        budget_exhausted: bool | None = None
        try:
            async with self._client.stream(
                "POST", f"{base_url}/v1/chat/completions", json=payload,
            ) as response:
                if response.is_error:
                    # llama-server puts the actual reason in the body
                    # ("Failed to parse messages: Missing tool call
                    # type ..."); raise_for_status() alone surfaced only
                    # "500 Internal Server Error" in the Assistant chat.
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    try:
                        detail = json.loads(body)["error"]["message"]
                    except (ValueError, KeyError, TypeError):
                        detail = body[:500]
                    raise httpx.HTTPStatusError(
                        f"llama-server {response.status_code} on /v1/chat/completions "
                        f"({model}): {detail}",
                        request=response.request, response=response,
                    )
                tool_frags: dict[int, dict[str, Any]] = {}
                tool_frags_emitted = False
                comptes: dict[str, Any] = {}
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    choices = event.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        if choices[0].get("finish_reason") is not None:
                            last_finish_reason = choices[0]["finish_reason"]

                        reasoning = delta.get("reasoning_content") or ""
                        if reasoning:
                            started = True
                            reasoning_chars += len(reasoning)
                            if reasoning_budget_tokens and reasoning_budget_tokens > 0 \
                                    and REASONING_BUDGET_EXHAUSTED_MARKER in reasoning:
                                budget_exhausted = True
                            yield StreamChunk("thinking", reasoning)

                        content = delta.get("content") or ""
                        if content:
                            started = True
                            yield StreamChunk("content", content)

                        for frag in delta.get("tool_calls") or []:
                            started = True
                            idx = frag.get("index", 0)
                            slot = tool_frags.setdefault(
                                idx, {"id": "", "function": {"name": "", "arguments": ""}},
                            )
                            if frag.get("id"):
                                slot["id"] = frag["id"]
                            fn = frag.get("function") or {}
                            if fn.get("name"):
                                slot["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["function"]["arguments"] += fn["arguments"]

                        if last_finish_reason is not None and tool_frags and not tool_frags_emitted:
                            calls = []
                            for slot in tool_frags.values():
                                args = slot["function"]["arguments"]
                                try:
                                    parsed_args: Any = json.loads(args) if args else {}
                                except json.JSONDecodeError:
                                    parsed_args = args
                                call: dict[str, Any] = {
                                    "function": {
                                        "name": slot["function"]["name"],
                                        "arguments": parsed_args,
                                    },
                                }
                                if slot["id"]:
                                    call["id"] = slot["id"]
                                calls.append(call)
                            yield StreamChunk("tool_calls", "", tool_calls=calls)
                            tool_frags_emitted = True

                    # Un seul fragment `usage` par appel. llama-server joint `usage` et `timings` au même événement ; Strata met
                    # `timings` sur celui de `finish_reason`, puis `usage` seul dans le suivant. Rendus un par un, le banc ne gardait
                    # que le second (aucune vitesse pour Mistral, Qwen4, Heretic et Inkling) et le chat comptait l'appel deux fois
                    # (2026-12-27).
                    if event.get("usage"):
                        comptes.update(event["usage"])
                    if event.get("timings"):
                        comptes["timings"] = event["timings"]
                    if event.get("usage") or event.get("timings"):
                        started = True
                        if not choices:
                            break
                if comptes:
                    comptes["provider"] = "llamacpp"
                    comptes["finish_reason"] = last_finish_reason
                    comptes["max_tokens_requested"] = max_tokens
                    comptes["reasoning_effort_requested"] = reasoning_effort
                    comptes["reasoning_budget_requested"] = reasoning_budget_tokens
                    comptes["reasoning_chars"] = reasoning_chars or None
                    if reasoning_budget_tokens and reasoning_budget_tokens > 0:
                        comptes["reasoning_budget_exhausted"] = bool(budget_exhausted)
                    yield StreamChunk("usage", "", data=comptes)
        except _CONNECTION_ERRORS as exc:
            if started:
                raise LlamaCppUnavailableError(
                    f"llama-server connection lost mid-response: {exc}"
                ) from exc
            raise LlamaCppUnavailableError(f"llama-server unreachable at {base_url}: {exc}") from exc

    async def rerank(
        self, model: str, query: str, documents: list[str],
    ) -> list[dict[str, Any]]:
        """`/v1/rerank` — no OpenAI/Ollama equivalent exists, so unlike
        every other method here this has no `OllamaClient` counterpart to
        stay symmetrical with; it exists only for llama-server. Returns
        the raw `results` list (`{"index", "relevance_score"}`, one per
        input document, in llama-server's own order — callers sort).
        Measured 2026-09-27 (G-46 2/2): Qwen3-Reranker-4B's third-party
        GGUF conversion answers 200 with `relevance_score` stuck at 0.0
        for every document — the reranker role therefore points at the
        0.6B tag, verified to score correctly, not a quality preference."""
        async with self._sous_bail(model, None, "reranker"):
            base_url = await self._ensure_server(model, None)
            try:
                response = await self._client.post(
                    f"{base_url}/v1/rerank", json={"query": query, "documents": documents},
                )
                response.raise_for_status()
            except (httpx.HTTPError,) as exc:
                raise LlamaCppUnavailableError(f"llama-server rerank call failed: {exc}") from exc
            return response.json()["results"]

    async def list_running_models(self) -> list[dict[str, Any]]:
        """Same field names Ollama's raw ``/api/ps`` entries use (``size``,
        ``size_vram``, ``context_length``, ``expires_at``) — callers that
        already read the Ollama shape (Runtime Center's loaded-models
        panel, `model_runtime_broker.status`) work against either backend
        without a second parsing branch. ``size``/``size_vram`` stay
        ``None`` rather than 0: llama-server does not report a per-process
        VRAM split the way Ollama does (see CLAUDE.md on `/api/ps` vs the
        real GPU counter) — 0 would read as "using no VRAM", which is
        false, not "not measured".
        """
        profile = self._manager.current_profile
        if profile is None:
            return []
        return [{
            "name": profile.tag,
            "size": None,
            "size_vram": None,
            "context_length": profile.context,
            "expires_at": None,
        }]

    async def list_local_models(self) -> list[dict[str, Any]]:
        from backend.runtime.llamacpp_catalog import list_catalog_tags

        return [{"name": tag} for tag in list_catalog_tags()]

    async def unload_model(self, model: str) -> None:
        profile = self._manager.current_profile
        if profile is not None and profile.tag == model:
            # §9.1 : l'éviction active (HOS-072) ne décharge pas un modèle
            # qu'un bail tient — elle couperait une inférence en cours.
            from backend.runtime.execution_lease import get_execution_scheduler

            tenants = get_execution_scheduler().tient(model)
            if tenants and self._manager is get_llamacpp_server_manager():
                logger.info("déchargement de %s refusé : tenu par %s", model,
                            ", ".join(b.source for b in tenants))
                return
            await self._manager.stop()

    async def health(self) -> bool:
        try:
            response = await self._client.get(f"{self._manager.base_url}/health", timeout=3.0)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        await self._client.aclose()
