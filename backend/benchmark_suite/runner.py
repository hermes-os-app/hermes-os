"""Runs one battery against one (model, role) profile — real inference,
real tools, real sandboxed code, start to finish.

Sequential by construction: one model at a time. `LlamaServerManager`
only ever serves one anyway, and running two profiles concurrently would
turn a measurement of the model into a measurement of GPU contention —
the exact reasoning `agentic_probe.py`'s exclusive lock already applies
to its own probe.

Never a mission: this module calls the model directly through the same
seam every other real inference path uses (`build_inference_client`), and
never through Hermes Agent — see CLAUDE.md's rule that Hermes Agent is
the one brain on a mission's path. A benchmark task is not a mission.

The run always reaches S8: a runtime failure fails *that task*, not the
run — three in a row triggers one llama-server reload (a crashed or
wedged server won't recover on its own) and the run keeps going.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from backend.runtime.llamacpp_catalog import LlamaCppProfile

from backend.benchmark_suite.schema import (
    InferenceProfile, RunConfig, RunSummary, TaskOutcome, TaskResult, TaskSpec,
    TelemetrySample,
)
from backend.benchmark_suite import regime
from backend.benchmark_suite.efficacite import mbu, profil_poids, repli_suspect
from backend.benchmark_suite.scoring import score_run
from backend.benchmark_suite.sandbox import run_code_tests
from backend.benchmark_suite.telemetry import measured_call, merge_load_time
from backend.benchmark_suite.tool_loop import run_tool_loop
from backend.benchmark_suite.tools_sim import SimWorld
from backend.benchmark_suite.validators import validate
from backend.benchmark_suite.vision_gen import generate as generate_image

EventCallback = Callable[[str, dict[str, Any]], None]

_MAX_CONSECUTIVE_RUNTIME_FAILURES = 3
_OOM_MARKERS = ("out of memory", "cuda error", "hip error", "cudamalloc", "vram")


def _classify_error(exc: Exception) -> TaskOutcome:
    text = str(exc).lower()
    if any(marker in text for marker in _OOM_MARKERS):
        return TaskOutcome.OOM
    return TaskOutcome.RUNTIME_ERROR


def _backend_unavailable_errors() -> tuple[type[Exception], ...]:
    from backend.connectors.llamacpp_client import LlamaCppUnavailableError
    from backend.connectors.ollama_client import OllamaUnavailableError

    return (LlamaCppUnavailableError, OllamaUnavailableError)


async def _ensure_backend(
    client: Any, profile: InferenceProfile
) -> tuple[str, float, Optional["LlamaCppProfile"]]:
    """(runtime name, load_s, llama_profile). Only llama.cpp has an explicit
    "make the server match this profile" step to time; an Ollama-routed
    profile has no separate load phase to measure here (its own
    keep_alive/eviction already happens inside the chat call). The
    resolved `LlamaCppProfile` is returned (not just its side effect on the
    running server) so the caller can record what was actually launched —
    see RunConfig's gpu_layers/flash_attn/ctk/ctv fields."""
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    if profile.model not in list_catalog_tags():
        return "ollama", 0.0, None

    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    manager = get_llamacpp_server_manager()
    llama_profile = resolve_profile(profile.model, profile.num_ctx, fenetre_de_banc=True)
    started = time.perf_counter()
    await manager.ensure(llama_profile)
    return "llamacpp", time.perf_counter() - started, llama_profile


async def _reload_backend(profile: InferenceProfile) -> None:
    """Forces a fresh llama-server after repeated runtime failures — a
    wedged process won't self-heal. No-op for Ollama, which owns its own
    process lifecycle."""
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    if profile.model not in list_catalog_tags():
        return
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    await get_llamacpp_server_manager().stop()


async def _warmup(client: Any, profile: InferenceProfile) -> float:
    started = time.perf_counter()
    async for _ in client.chat_events(
        profile.model, [{"role": "user", "content": "Reply with one word: ready."}],
        num_ctx=profile.num_ctx, temperature=profile.temperature, top_p=profile.top_p,
        max_tokens=profile.max_tokens,
    ):
        pass
    return time.perf_counter() - started


#: 128 jetons à 10 tok/s tiennent en 13 s ; au-delà, la machine ne sert pas.
_REGIME_APPEL_S = 60.0
_REGIME_TOTAL_S = 180.0


def _poids_servis(model: str) -> tuple[Any, bool]:
    try:
        return profil_poids(model)
    except Exception:
        return None, False


async def _efficacite(client: Any, profile: InferenceProfile, poids: Any,
                      speculatif: bool, *, sonder: bool = True) -> dict[str, Any]:
    """§9.3 A-2/A-3 : le débit en régime (même appel répété jusqu'à un CV
    sous 5 %), son énergie par jeton, et le MBU qu'il implique. Au mieux :
    une sonde qui échoue ne fait pas échouer un run déjà mesuré."""
    async def appel() -> TelemetrySample:
        _, _, t = await asyncio.wait_for(measured_call(
            client, profile.model, [{"role": "user", "content": regime.CONSIGNE}],
            num_ctx=profile.num_ctx, temperature=0.0, think=False,
            max_tokens=regime.JETONS,
        ), timeout=_REGIME_APPEL_S)
        return t

    if not sonder:
        resultat: dict[str, Any] = {"stable": None, "erreur": "aucune tâche n'a rendu de débit"}
    else:
        resultat = await _sonder(appel)
    if poids is not None:
        valeur = mbu(poids.octets_actifs, resultat.get("generation_tps"))
        resultat.update({
            "octets_actifs": poids.octets_actifs,
            "octets_total": poids.octets_total,
            "experts": poids.experts, "experts_actifs": poids.experts_actifs,
            "mbu": valeur, "speculatif": speculatif,
            "repli_suspect": repli_suspect(valeur, speculatif=speculatif),
        })
    return resultat


async def _sonder(appel: Callable[[], Any]) -> dict[str, Any]:
    try:
        # Bornée : un serveur bloqué ne doit pas retenir un run déjà mesuré.
        return await asyncio.wait_for(regime.mesurer_regime(appel),
                                      timeout=_REGIME_TOTAL_S)
    except asyncio.TimeoutError:
        return {"stable": None, "erreur": "sonde de régime hors délai"}
    except Exception as exc:
        return {"stable": None, "erreur": f"{type(exc).__name__}: {exc}"}


def _hardware_snapshot() -> dict[str, Any]:
    try:
        from backend.runtime.resources.vram_physique import (
            occupation_physique_octets, vram_total_linux,
        )

        total = vram_total_linux()
        used = occupation_physique_octets()
        return {
            "vram_total_mb": total // (1024 * 1024) if total else None,
            "vram_used_mb": used // (1024 * 1024) if used is not None else None,
        }
    except Exception:
        return {}


async def _run_one_task(client: Any, profile: InferenceProfile, task: TaskSpec) -> TaskResult:
    started = time.time()
    outcome = TaskOutcome.OK
    score = 0.0
    detail: dict[str, Any] = {}
    output_text = ""
    error = ""
    telemetry = TelemetrySample()
    input_snapshot: Any = None
    think = task.think if task.think is not None else profile.think
    max_tokens = task.max_tokens if task.max_tokens is not None else profile.max_tokens

    async def _do_call() -> Any:
        nonlocal output_text, telemetry, input_snapshot

        if task.world is not None or task.tools:
            world = SimWorld(seed=task.world)
            messages = task.messages or [{"role": "user", "content": task.prompt or ""}]
            input_snapshot = {"messages": messages, "world_seed": task.world}
            content, tele = await run_tool_loop(
                client, profile.model, messages, world, task.tools,
                num_ctx=profile.num_ctx, think=think,
                temperature=profile.temperature, top_p=profile.top_p,
                max_tokens=max_tokens,
                reasoning_effort=profile.reasoning_effort,
                reasoning_budget_tokens=profile.reasoning_budget_tokens,
            )
            output_text, telemetry = content, tele
            return {"world": world}

        if task.image is not None:
            img_b64, computed_answer = generate_image(
                task.image["generator"], int(task.image.get("seed", 0)),
                task.image.get("args") or {},
            )
            messages = [{"role": "user", "content": task.prompt or "", "images": [img_b64]}]
            input_snapshot = {"prompt": task.prompt, "image": task.image}
            content, _, tele = await measured_call(
                client, profile.model, messages, num_ctx=profile.num_ctx, think=think,
                temperature=profile.temperature, top_p=profile.top_p,
                max_tokens=max_tokens,
                reasoning_effort=profile.reasoning_effort,
                reasoning_budget_tokens=profile.reasoning_budget_tokens,
            )
            output_text, telemetry = content, tele
            return {"computed_answer": computed_answer}

        messages = task.messages or [{"role": "user", "content": task.prompt or ""}]
        input_snapshot = {"messages": messages}
        content, _, tele = await measured_call(
            client, profile.model, messages, num_ctx=profile.num_ctx, think=think,
            temperature=profile.temperature, top_p=profile.top_p,
            max_tokens=max_tokens,
            reasoning_effort=profile.reasoning_effort,
            reasoning_budget_tokens=profile.reasoning_budget_tokens,
        )
        output_text, telemetry = content, tele
        return None

    call_ok = False
    try:
        extra = await asyncio.wait_for(_do_call(), timeout=task.timeout_s)
        call_ok = True
    except asyncio.TimeoutError:
        outcome = TaskOutcome.TIMEOUT
        error = f"timed out after {task.timeout_s}s"
        # A wall-clock timeout during unbounded/high-effort reasoning is a
        # different failure than a stuck server, and must not be read as
        # one — this is the config that was actually in flight, recorded
        # even though the cancelled call never got to return telemetry
        # for it (asyncio.wait_for tears down the coroutine before any
        # `nonlocal telemetry` assignment runs, so there is no partial
        # measurement to fall back on here, only the request context).
        detail = {
            "think": think, "max_tokens_requested": max_tokens,
            "reasoning_effort_requested": profile.reasoning_effort,
            "reasoning_budget_requested": profile.reasoning_budget_tokens,
            "likely_unbounded_reasoning_timeout": bool(
                think and profile.reasoning_budget_tokens in (None, -1)
            ),
        }
    except _backend_unavailable_errors() as exc:
        outcome = _classify_error(exc)
        error = f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        # An unexpected failure in the call itself (a server error, a
        # dropped connection not already covered above) — classified the
        # same way as a connection failure (e.g. an OOM can surface as a
        # plain HTTP 500 from llama-server rather than a connection drop;
        # the message still carries the marker `_classify_error` checks
        # for). A validator bug is handled separately below: this path
        # only ever sees exceptions from the model/runtime call itself.
        outcome = _classify_error(exc)
        error = f"{type(exc).__name__}: {exc}"

    if call_ok:
        try:
            ctx: dict[str, Any] = {"run_code": run_code_tests}
            validator_args = dict(task.validator_args)
            if isinstance(extra, dict):
                if "world" in extra:
                    ctx["world"] = extra["world"]
                if "computed_answer" in extra and "expected" not in validator_args:
                    validator_args["expected"] = extra["computed_answer"]

            score, detail = validate(task.validator, output_text, validator_args, ctx)
            if score <= 0.0 and not output_text.strip() and not detail:
                outcome = TaskOutcome.INVALID_OUTPUT
        except Exception as exc:
            # The model/runtime answered fine; this battery's own
            # validator (or its validator_args/expected wiring) is what
            # broke. Never conflated with RUNTIME_ERROR — that would blame
            # the model for a bug in this codebase (CLAUDE.md: "ni un
            # echec sur parole").
            outcome = TaskOutcome.VALIDATOR_ERROR
            error = f"{type(exc).__name__}: {exc}"

    finished = time.time()
    return TaskResult(
        task=task, outcome=outcome, score=score,
        passed=(score >= 0.999 and outcome == TaskOutcome.OK),
        detail=detail, input_snapshot=input_snapshot, output_text=output_text,
        error=error, telemetry=telemetry, started_at=started, finished_at=finished,
    )


class BenchmarkRunner:
    def __init__(self, store: Any) -> None:
        self._store = store

    async def run(
        self, config: RunConfig, tasks: list[TaskSpec], *,
        cancel_event: Optional[asyncio.Event] = None,
        on_event: Optional[EventCallback] = None,
        client: Optional[Any] = None,
    ) -> RunSummary:
        """`client=None` (every production call site): resolve and load
        the backend from `config/models.yaml`'s shared catalog, exactly as
        before. `client=<already-connected client>`: the caller has
        already ensured its own server is up and reachable through this
        client — used for a model served by an isolated, non-shared
        llama-server (e.g. the PrismML fork built for Bonsai2 alone, per
        CLAUDE.md's isolation rule for that fork) whose tag deliberately
        has no shared-catalog entry, so `_ensure_backend`'s catalog lookup
        cannot and must not be asked to resolve it. Reuses every other
        step (task loop, telemetry, scoring, persistence) unchanged — an
        isolated model is not a second benchmarking mechanism, only a
        different way of getting an already-live client."""
        on_event = on_event or (lambda *_: None)
        cancel_event = cancel_event or asyncio.Event()

        external_client = client is not None
        if not external_client:
            from backend.connectors.inference_client import build_inference_client
            from backend.core.config import get_settings

            client = build_inference_client(
                get_settings(), timeout=180.0, default_num_ctx=config.profile.num_ctx,
            )
        # Written before the backend is resolved: a model that fails to
        # even load must still show up in history as a failed run, not
        # vanish silently because nothing was ever recorded for it.
        self._store.create_run(config, hardware=_hardware_snapshot())
        try:
            if external_client:
                # Already ensured by the caller — load_s is genuinely
                # unmeasured here (0.0, not guessed), not "instant".
                runtime, load_s, llama_profile = "llamacpp", 0.0, None
            else:
                runtime, load_s, llama_profile = await _ensure_backend(client, config.profile)
            config.runtime = runtime
            self._store.set_runtime(config.run_id, runtime)
            if llama_profile is not None:
                config.gpu_layers = llama_profile.gpu_layers
                config.flash_attn = llama_profile.flash_attn
                config.ctk = llama_profile.ctk
                config.ctv = llama_profile.ctv
                self._store.set_llamacpp_runtime_config(
                    config.run_id, gpu_layers=llama_profile.gpu_layers,
                    flash_attn=llama_profile.flash_attn,
                    ctk=llama_profile.ctk, ctv=llama_profile.ctv,
                )
            on_event("benchmark.started", {
                "run_id": config.run_id, "role": config.role.value,
                "model": config.profile.model, "total": len(tasks),
            })

            try:
                warmup_s = await _warmup(client, config.profile)
            except Exception:
                warmup_s = None  # best-effort; a broken warmup must not abort the run

            poids, speculatif = _poids_servis(config.profile.model)
            results: list[TaskResult] = []
            consecutive_failures = 0
            for index, task in enumerate(tasks):
                if cancel_event.is_set():
                    break

                result = await _run_one_task(client, config.profile, task)
                if index == 0:
                    result.telemetry = merge_load_time(
                        result.telemetry, load_s=load_s, warmup_s=warmup_s)
                if poids is not None:
                    result.telemetry = replace(result.telemetry, mbu=mbu(
                        poids.octets_actifs, result.telemetry.generation_tokens_per_s))

                results.append(result)
                self._store.record_task_result(config.run_id, result)
                on_event("benchmark.task_completed", {
                    "run_id": config.run_id, "task_id": task.id, "step": task.step,
                    "index": index + 1, "total": len(tasks),
                    "outcome": result.outcome.value, "score": result.score,
                })

                if result.outcome == TaskOutcome.RUNTIME_ERROR:
                    consecutive_failures += 1
                    if consecutive_failures >= _MAX_CONSECUTIVE_RUNTIME_FAILURES:
                        if external_client:
                            # _reload_backend/_ensure_backend both resolve
                            # against the shared catalog, which by
                            # definition has no entry for an externally
                            # supplied client's model — reloading it here
                            # would either no-op silently or mislabel the
                            # runtime. The caller owns this server's
                            # lifecycle; a wedged isolated server is left
                            # to keep failing honestly rather than papered
                            # over.
                            pass
                        else:
                            await _reload_backend(config.profile)
                            await _ensure_backend(client, config.profile)
                            # gpu_layers/flash_attn/ctk/ctv were already
                            # recorded from the first _ensure_backend call
                            # above and are invariant for this profile —
                            # a reload restarts the same server config, it
                            # doesn't change it.
                        consecutive_failures = 0
                else:
                    consecutive_failures = 0

            cancelled = cancel_event.is_set()
            if not cancelled:
                # Sans une seule tâche qui ait rendu un débit, le serveur ne
                # répond pas : la sonde ne ferait qu'attendre ses délais.
                servi = any(r.telemetry.generation_tokens_per_s for r in results)
                self._store.set_efficacite(config.run_id, await _efficacite(
                    client, config.profile, poids, speculatif, sonder=servi))
            summary = score_run(config.run_id, results)
            status = "cancelled" if cancelled else "completed"
            self._store.finish_run(config.run_id, status=status, summary=summary)
            on_event("benchmark.cancelled" if cancelled else "benchmark.completed", {
                "run_id": config.run_id, "global_pct": summary.global_pct,
                "frontier": summary.frontier,
            })
            return summary
        except Exception as exc:
            self._store.finish_run(config.run_id, status="failed", summary=None,
                                   error=f"{type(exc).__name__}: {exc}")
            on_event("benchmark.failed", {"run_id": config.run_id, "error": str(exc)})
            raise
        finally:
            await client.aclose()
