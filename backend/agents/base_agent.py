"""Abstract base class every Hermes agent implements.

An agent does not own a fixed model — it asks the ModelRouter for the best
model given a task_type, so the economy-of-VRAM principle (§7, principle 10
of the cahier des charges) is enforced centrally rather than per agent.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, ClassVar, Optional

#: Real tool-calling rounds are bounded: a model that keeps asking for the
#: same tool without ever producing a final answer stops after this many
#: round trips rather than looping forever.
_MAX_TOOL_ROUNDS = 3

from backend.connectors.ollama_client import OllamaClientProtocol, StreamChunk
from backend.core.router import ModelRouter, RoutingDecision, contexte_requis
from backend.runtime.reglages_modele import echantillonnage

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    name: ClassVar[str]

    def __init__(
        self,
        ollama_client: OllamaClientProtocol,
        router: ModelRouter,
        models_config: dict,
        cloud_client: Optional[Any] = None,
    ) -> None:
        """``cloud_client`` (HOS-066C) is an ``OpenRouterClient``-shaped
        object (``chat_events(model, messages, ...)``), optional and
        ``None`` by default — every agent runs local-only unless the
        bootstrap wires one in (only when ``OPENROUTER_API_KEY`` is
        configured). It is a *resilience* fallback, not a capability
        escalation: it is only ever tried when the local stream fails
        before yielding a single chunk — see ``respond_events``."""
        self._ollama = ollama_client
        self._router = router
        self._models_config = models_config
        self._cloud_client = cloud_client

    @property
    @abstractmethod
    def default_task_type(self) -> str:
        """Task type used to look up a model in the routing matrix when the
        caller doesn't specify one explicitly."""

    async def routing_decision(
        self, task_type: str | None = None, *,
        forced_role: str | None = None, forced_thinking: bool | None = None,
        forced_reasoning_effort: str | None = None,
        forced_reasoning_budget_tokens: int | None = None,
        required_ctx: int = 0,
    ) -> RoutingDecision:
        """``required_ctx`` (2026-09-28): the window the request needs,
        from ``contexte_requis`` — see ``ModelRouter.select_model``. A
        manual pick ignores it: the operator chose that model.

        ``forced_role`` (HOS-075 — manual model choice / reasoning effort
        from the Assistant) bypasses ranking entirely: the named role *is*
        the decision. Still resolved through the same ``RoutingDecision``
        shape as automatic routing, so a manual pick is exactly as visible
        in the audit log and the "why this model?" panel as an automatic
        one — never a second, undocumented code path.

        ``forced_reasoning_effort`` (2026-09-26, Model Picker §12) only has
        an effect together with ``forced_role``: effort levels differ from
        one template to the next, and the auto-routing path has no model to
        validate them against before it has picked one. ``forced_thinking``
        and ``forced_reasoning_budget_tokens`` apply in auto routing too
        since 2026-10-01 (the chat's reasoning button), to the routed model
        when its template accepts them (``ModelRouter.avec_reflexion_choisie``)."""
        resolved_task_type = task_type or self.default_task_type
        if forced_role is not None:
            return self._router.decision_for_role(
                forced_role, resolved_task_type, thinking=forced_thinking,
                reasoning_effort=forced_reasoning_effort,
                reasoning_budget_tokens=forced_reasoning_budget_tokens,
            )
        running = await self._ollama.list_running_models()
        loaded_tags = self._router.running_model_tags(running)
        if required_ctx:
            decision = self._router.select_model(
                resolved_task_type,
                loaded_models=loaded_tags,
                required_ctx=required_ctx,
            )
        else:
            decision = self._router.select_model(
                resolved_task_type,
                loaded_models=loaded_tags,
            )
        # 2026-10-01 : la réflexion et sa limite de jetons, choisies par
        # l'opérateur, valent aussi en routage automatique — appliquées au
        # modèle retenu s'il les accepte (`avec_reflexion_choisie`).
        avec = getattr(self._router, "avec_reflexion_choisie", None)
        if avec is None or (forced_thinking is None and forced_reasoning_budget_tokens is None):
            return decision
        return avec(decision, thinking=forced_thinking,
                    reasoning_budget_tokens=forced_reasoning_budget_tokens)

    async def modeles_charges(self) -> list[str]:
        """Les tags réellement chargés, lus comme `select_model` les lit."""
        return self._router.running_model_tags(await self._ollama.list_running_models())

    def candidats_de_routage(self, task_type: str, retenu: str, loaded: list[str],
                             required_ctx: int = 0) -> list[dict]:
        """Pourquoi ce rôle plutôt qu'un autre (2026-09-27) — la table de
        routage relue avec les mêmes entrées que la décision."""
        return self._router.candidats(task_type, retenu, loaded_models=loaded,
                                      required_ctx=required_ctx)

    def generation_params(self, sensitivity: str = "standard") -> dict:
        return self._models_config["generation_defaults"][sensitivity]

    @staticmethod
    def _reasoning_kwargs(decision: RoutingDecision) -> dict[str, Any]:
        """`reasoning_effort`/`reasoning_budget_tokens`, included only when
        the role actually set one (2026-09-26). Unlike `think`/`num_ctx`,
        which every role has always carried a value for, most roles have
        no measured reasoning setting yet — sending an explicit `None`
        keyword would still reach every injected test double's
        `chat_events`, and several of those (unlike `_ollama.chat_events`
        itself) have no `**kwargs` catch-all for a parameter that didn't
        exist before this pass."""
        kwargs: dict[str, Any] = {}
        if decision.reasoning_effort is not None:
            kwargs["reasoning_effort"] = decision.reasoning_effort
        if decision.reasoning_budget_tokens is not None:
            kwargs["reasoning_budget_tokens"] = decision.reasoning_budget_tokens
        return kwargs

    async def respond(
        self,
        messages: list[dict[str, Any]],
        *,
        task_type: str | None = None,
        sensitivity: str = "standard",
    ) -> tuple[RoutingDecision, AsyncIterator[str]]:
        """Resolve a model via the router, then return the routing decision
        alongside the streamed response so callers can log/display both."""
        decision, events = await self.respond_events(
            messages, task_type=task_type, sensitivity=sensitivity
        )

        async def content_only():
            async for chunk in events:
                if chunk.kind == "content":
                    yield chunk.text

        return decision, content_only()

    async def respond_events(
        self,
        messages: list[dict[str, Any]],
        *,
        task_type: str | None = None,
        sensitivity: str = "standard",
        forced_role: str | None = None,
        forced_thinking: bool | None = None,
        forced_reasoning_effort: str | None = None,
        forced_reasoning_budget_tokens: int | None = None,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_executor: Optional[Callable[[str, dict[str, Any]], Awaitable[str]]] = None,
    ) -> tuple[RoutingDecision, AsyncIterator[StreamChunk]]:
        """Same as `respond`, but the reasoning phase is surfaced instead
        of discarded — for callers with a human on the other end, who
        would otherwise face a silent wait as long as the reasoning takes
        (measured: 42 s on a code_analysis task).

        ``tools``/``tool_executor`` (real internet search, Assistant chat
        feedback round) are both optional and ``None`` by default, so
        every existing caller is unaffected. Passing ``tools`` without a
        ``tool_executor`` would let a model ask for a tool call that never
        runs — the caller must supply both or neither.
        """
        decision = await self.routing_decision(
            task_type, forced_role=forced_role, forced_thinking=forced_thinking,
            forced_reasoning_effort=forced_reasoning_effort,
            forced_reasoning_budget_tokens=forced_reasoning_budget_tokens,
            required_ctx=contexte_requis(messages),
        )
        params = self.generation_params(sensitivity)
        resolved_task_type = task_type or self.default_task_type

        if tools and tool_executor is not None:
            stream = self._stream_with_tools(
                list(messages), decision, params, resolved_task_type,
                tools, tool_executor,
            )
            return decision, self._sous_bail(stream, decision, resolved_task_type)

        # Constructed here, in a plain async method, not inside the
        # generator below — chat_events() is itself an async generator
        # function for the real OllamaClient (and is expected to be for any
        # OllamaClientProtocol implementation), so calling it does not run
        # any of its body; only iterating does. Keeping the call at this
        # level preserves that same "call now, iterate later" timing
        # exactly as before this method existed, rather than deferring the
        # call itself into the wrapper's lazy body.
        local_stream = self._ollama.chat_events(
            decision.model,
            messages,
            **echantillonnage(decision.model, params),
            # From the routing decision, not resolved here: the value is
            # per task_type (config/models.yaml → `thinking`) and must be
            # the same one the audit log records. See §22.1 — reasoning
            # costs ~3.5 s of silence before the first visible word.
            think=decision.thinking,
            # Per-role, chosen from real benchmark data (HOS-065C) — every
            # chat_events() call used to fall back to one global default
            # (8192) regardless of which model it was actually talking to.
            num_ctx=decision.num_ctx,
            # 2026-09-26 : same source as `thinking`/`num_ctx` just above —
            # a role's own config/models.yaml entry, never invented here;
            # see `_reasoning_kwargs` for why this is conditional.
            **self._reasoning_kwargs(decision),
        )
        stream = self._stream_with_cloud_fallback(
            local_stream, params, resolved_task_type, messages,
        )
        return decision, self._sous_bail(stream, decision, resolved_task_type)

    #: Combien un tour attend qu'une exécution libère llama-server avant
    #: d'être refusé. Court : un humain attend la réponse, et le refus dit
    #: qui tient le serveur — mieux qu'une minute de silence.
    ATTENTE_BAIL_S = 10.0

    async def _sous_bail(
        self, stream: AsyncIterator[StreamChunk], decision: RoutingDecision,
        task_type: str,
    ) -> AsyncIterator[StreamChunk]:
        """§9.1 : le flux ne démarre que sous un `ExecutionLease`.

        Avant, un tour de chat sur un autre rôle que celui d'une mission en
        cours faisait basculer llama-server sous elle : la mission perdait
        son modèle en pleine inférence. Le bail est pris à la première
        itération — l'appelant a déjà la décision pour ses en-têtes — et
        rendu quoi qu'il arrive, déconnexion du client comprise. La
        décision est celle de `ModelRouter`, reprise telle quelle.
        """
        from backend.runtime.execution_lease import _bail_courant, get_execution_scheduler

        ordo = get_execution_scheduler()
        bail = await ordo.accorder_async(
            decision=decision, source=f"agent:{self.name}", task_type=task_type,
            decideur="ModelRouter", raison=decision.reason,
            attente_s=self.ATTENTE_BAIL_S,
            # Le chat tournait sans admission ; un refus de la marge d'admission
            # est servi et affiché, pas transformé en panne (voir
            # `CanonicalExecutionScheduler.accorder`). La garde de bascule,
            # elle, s'applique pleinement.
            si_refus="servir")
        jeton = _bail_courant.set(bail)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            try:
                _bail_courant.reset(jeton)
            except ValueError:
                pass
            ordo.liberer(bail)

    async def _stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        decision: RoutingDecision,
        params: dict,
        task_type: str,
        tools: list[dict[str, Any]],
        tool_executor: Callable[[str, dict[str, Any]], Awaitable[str]],
    ) -> AsyncIterator[StreamChunk]:
        """Real tool-calling round trip (Assistant chat feedback round).

        A model can ask for a tool in its first turn; this actually
        executes it via ``tool_executor`` and feeds the real result back
        for a second (bounded) turn — offering ``tools`` without this loop
        would let the model ask for a search that nothing ever performs,
        which is a more elaborate way of silently ignoring the request.
        Bounded to ``_MAX_TOOL_ROUNDS`` so a model that keeps asking for
        tools without ever answering cannot hang the response forever.
        """
        working_messages = list(messages)
        for _round in range(_MAX_TOOL_ROUNDS):
            local_stream = self._ollama.chat_events(
                decision.model, working_messages,
                **echantillonnage(decision.model, params),
                think=decision.thinking, num_ctx=decision.num_ctx,
                tools=tools,
                **self._reasoning_kwargs(decision),
            )
            pending_calls: list[dict[str, Any]] = []
            async for chunk in self._stream_with_cloud_fallback(
                local_stream, params, task_type, working_messages,
            ):
                if chunk.kind == "tool_calls":
                    pending_calls.extend(chunk.tool_calls or [])
                yield chunk

            if not pending_calls:
                return

            working_messages.append({
                "role": "assistant", "content": "", "tool_calls": pending_calls,
            })
            for call in pending_calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                arguments = fn.get("arguments") or {}
                try:
                    result = await tool_executor(name, arguments)
                except Exception as exc:
                    result = f"Tool {name!r} failed: {type(exc).__name__}: {exc}"
                yield StreamChunk(
                    "tool_result", "",
                    tool_calls=[{"name": name, "arguments": arguments, "result": str(result)[:4000]}],
                )
                working_messages.append({"role": "tool", "content": str(result), "tool_name": name})

        # Ran out of rounds without a final answer — observed in practice
        # (gpt-oss:20b) as the model repeatedly refining its search query
        # instead of ever answering from what it already has. Rather than
        # a dead-end apology, force one last real call with no `tools`
        # offered: it physically cannot ask for another search, so it has
        # to synthesize from the real results already gathered above.
        final_stream = self._ollama.chat_events(
            decision.model,
            working_messages + [{
                "role": "user",
                "content": (
                    "Réponds maintenant avec les informations déjà trouvées "
                    "ci-dessus, du mieux que tu peux — aucune nouvelle "
                    "recherche n'est disponible."
                ),
            }],
            **echantillonnage(decision.model, params),
            think=decision.thinking, num_ctx=decision.num_ctx,
            **self._reasoning_kwargs(decision),
        )
        async for chunk in self._stream_with_cloud_fallback(
            final_stream, params, task_type, working_messages,
        ):
            yield chunk

    async def _stream_with_cloud_fallback(
        self,
        local_stream: AsyncIterator[StreamChunk],
        params: dict,
        task_type: str,
        messages: list[dict[str, Any]],
    ) -> AsyncIterator[StreamChunk]:
        """Local is the unconditional first attempt. A cloud retry (HOS-066C)
        only happens if the local stream fails *before yielding a single
        chunk* — the same guard OllamaClient.chat_events() already applies
        to its own reconnect-on-drop logic (backend/connectors/
        ollama_client.py's ``started`` flag): once the caller has received
        part of an answer, switching runtimes would risk a duplicated or
        incoherent response, which is worse than a clean failure.
        """
        started = False
        local_error: Exception | None = None
        try:
            async for chunk in local_stream:
                started = True
                yield chunk
            return
        except Exception as exc:
            local_error = exc
            if started or self._cloud_client is None:
                raise

        logger.warning(
            "%s: local runtime unreachable (%s: %s) — trying a cloud fallback",
            self.name, type(local_error).__name__, local_error,
        )
        from backend.model_intelligence.routes import get_cloud_fallback_model

        cloud_model = get_cloud_fallback_model(task_type)
        if cloud_model is None:
            raise RuntimeError(
                f"{self.name}: local runtime unreachable and no cloud fallback "
                "is currently available"
            ) from local_error
        async for chunk in self._cloud_client.chat_events(
            cloud_model, messages,
            temperature=params["temperature"], top_p=params["top_p"],
        ):
            yield chunk
