"""Process-wide façade: start/cancel/status/history/compare.

One run at a time, by construction — same whole-GPU discipline as
`agentic_probe.py`'s exclusive lock and this package's own runner.py: two
concurrent runs would each think they have the GPU to themselves.

The run executes on its own background thread with its own event loop
(same bridge `BenchmarkScheduler._ensure_loop`/`_run_coro` already uses),
because `start()` is called from FastAPI's sync/threadpool path and must
return the run_id immediately — the run itself can take many minutes.
"""
from __future__ import annotations

import asyncio
import threading
from contextlib import AsyncExitStack
from typing import Any, Optional

from backend.benchmark_suite import registry
from backend.benchmark_suite.profiles import custom_profile, profile_for
from backend.benchmark_suite.runner import BenchmarkRunner
from backend.benchmark_suite.schema import BENCHMARK_VERSION, Mode, Role, RunConfig
from backend.benchmark_suite.store import BenchmarkStore, new_run_id

#: §9.3 A-4 : suites reconnues (ToolCall-15…). Publiés par nom composé, si
#: bien que la liste blanche de l'EventHub doit les apprendre d'ici —
#: `collect_known_topics` enregistre ce catalogue.
BENCHMARK_RECONNUE_EVENTS: dict[str, str] = {
    "started": "benchmark.reconnue.started",
    "progress": "benchmark.reconnue.progress",
    "completed": "benchmark.reconnue.completed",
}


class BenchmarkAlreadyRunningError(RuntimeError):
    """Refuses rather than queueing — see the module docstring."""


def _qualification_en_cours() -> bool:
    """Le moteur de qualification tient-il la carte ? Les deux moteurs se
    consultent : deux mesures simultanées croiraient chacune avoir la
    carte pour elle seule."""
    try:
        from backend.benchmark_suite.qualif.campagne import campagne_active

        return campagne_active()
    except Exception:  # noqa: BLE001 - module absent : rien ne tourne
        return False


class BenchmarkEngine:
    def __init__(self, store: Optional[BenchmarkStore] = None) -> None:
        self._store = store or BenchmarkStore()
        self._lock = threading.Lock()
        self._active_run_id: Optional[str] = None
        self._cancel_event: Optional[asyncio.Event] = None

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._loop_lock = threading.Lock()

        interrupted = self._store.mark_interrupted_runs()
        if interrupted:
            import logging

            logging.getLogger("hermes_os.benchmark_suite.engine").warning(
                "%d benchmark run(s) marked interrupted at startup — their "
                "carrier process was gone", interrupted,
            )

    # ── async/sync bridge — same pattern as BenchmarkScheduler ──────────

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._loop_lock:
            if self._loop is not None and not self._loop.is_closed():
                return self._loop
            ready = threading.Event()

            def runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                ready.set()
                loop.run_forever()

            self._loop_thread = threading.Thread(
                target=runner, name="hermes-benchmark-suite", daemon=True)
            self._loop_thread.start()
            ready.wait(timeout=10)
            if self._loop is None:  # pragma: no cover - thread start failure
                raise RuntimeError("could not start the benchmark suite event loop")
            return self._loop

    def _publish(self, event_type: str, payload: dict[str, Any]) -> None:
        try:
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish(event_type, payload)
        except Exception:
            pass  # a benchmark run must not fail because the event bus is down

    # ── lifecycle ────────────────────────────────────────────────────

    def start(
        self, *, role: Role, mode: Mode, model: str,
        num_ctx: Optional[int] = None, max_tokens: int = 1024,
        think: Optional[bool] = None, request_source: str = "models_center",
        reasoning_effort: Optional[str] = None,
        reasoning_budget_tokens: Optional[int] = None,
    ) -> str:
        with self._lock:
            if self._active_run_id is not None:
                raise BenchmarkAlreadyRunningError(
                    f"benchmark {self._active_run_id!r} is already running — "
                    "wait for it to finish or cancel it first"
                )
            if _qualification_en_cours():
                raise BenchmarkAlreadyRunningError(
                    "une campagne de qualification tient la carte — attendre ou l'annuler")

            profile = profile_for(role, model) or custom_profile(
                role, model, num_ctx=num_ctx, max_tokens=max_tokens, think=think,
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )
            overridden = (
                num_ctx is not None or max_tokens != 1024 or think is not None
                or reasoning_effort is not None or reasoning_budget_tokens is not None
            )
            if overridden:
                from dataclasses import replace

                profile = replace(
                    profile,
                    num_ctx=num_ctx if num_ctx is not None else profile.num_ctx,
                    max_tokens=max_tokens, think=think if think is not None else profile.think,
                    reasoning_effort=(
                        reasoning_effort if reasoning_effort is not None
                        else profile.reasoning_effort
                    ),
                    reasoning_budget_tokens=(
                        reasoning_budget_tokens if reasoning_budget_tokens is not None
                        else profile.reasoning_budget_tokens
                    ),
                )

            tasks = registry.select_tasks(role, quick=(mode == Mode.QUICK))
            run_id = new_run_id()
            config = RunConfig(
                run_id=run_id, role=role, mode=mode, profile=profile,
                benchmark_version=BENCHMARK_VERSION,
                task_set_hash=registry.task_set_hash(role),
                request_source=request_source,
            )

            loop = self._ensure_loop()
            cancel_event = asyncio.Event()
            self._active_run_id = run_id
            self._cancel_event = cancel_event

        asyncio.run_coroutine_threadsafe(
            self._run_and_clear(config, tasks, cancel_event), loop)
        return run_id

    async def _run_and_clear(self, config: RunConfig, tasks: list, cancel_event: asyncio.Event) -> None:
        try:
            await BenchmarkRunner(self._store).run(
                config, tasks, cancel_event=cancel_event, on_event=self._publish)
            self._feed_model_intelligence(config)
            self._feed_catalogue(config)
        except Exception:
            pass  # already recorded as "failed" by the runner; nothing left to propagate to
        finally:
            with self._lock:
                if self._active_run_id == config.run_id:
                    self._active_run_id = None
                    self._cancel_event = None

    def _feed_model_intelligence(self, config: RunConfig) -> None:
        """Benchmark Suite → Model Evidence → Model Intelligence, the real
        pipeline (Phase 4) — a completed run's Evidence is pushed into the
        shared PerformanceAnalyzer the moment it exists, rather than only on
        request. Best-effort and silent on failure, same discipline as
        ``_publish``: a benchmark that already scored and persisted
        correctly must not be reported as failed because this optional,
        secondary side effect broke."""
        try:
            from backend.benchmark_suite.evidence import evidence_for
            from backend.model_intelligence.benchmark_evidence_adapter import ingest_evidence
            from backend.model_intelligence.routes import _get_analyzer  # noqa: SLF001

            evidence = evidence_for(self._store, model=config.profile.model, role=config.role.value)
            if evidence is not None and evidence.run_id == config.run_id:
                ingest_evidence(_get_analyzer(), evidence)
        except Exception:
            import logging

            logging.getLogger("hermes_os.benchmark_suite.engine").debug(
                "evidence ingestion into model intelligence failed", exc_info=True)

    def _feed_catalogue(self, config: RunConfig) -> None:
        """Benchmark Suite → Catalogue mesuré (2026-10-09) : le même geste
        que `_feed_model_intelligence`, vers `BenchStore` plutôt que
        `PerformanceAnalyzer` — voir `campagne_catalogue.verser_run`. Un
        run individuel lancé depuis l'onglet Benchmark nourrit le
        catalogue exactement comme un run lancé par la campagne : un seul
        chemin d'écriture. Best-effort et silencieux, même discipline que
        `_feed_model_intelligence`."""
        try:
            from backend.model_intelligence.campagne_catalogue import verser_run

            verser_run(config.run_id, suite_store=self._store)
        except Exception:
            import logging

            logging.getLogger("hermes_os.benchmark_suite.engine").debug(
                "versement du run vers le catalogue mesuré échoué", exc_info=True)

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            if self._active_run_id != run_id or self._cancel_event is None:
                return False
            cancel_event, loop = self._cancel_event, self._loop
        if loop is not None:
            loop.call_soon_threadsafe(cancel_event.set)
        return True

    def active(self) -> Optional[dict[str, Any]]:
        with self._lock:
            if self._active_run_id is None:
                return None
            if self._active_run_id.startswith("rec_"):
                return self.reconnues().lire(self._active_run_id)
            return self._store.get_run(self._active_run_id)

    # ── suites reconnues (§9.3 A-4) ──────────────────────────────────

    def reconnues(self) -> Any:
        from backend.benchmark_suite.reconnues.store import SuitesReconnuesStore

        if getattr(self, "_reconnues", None) is None:
            self._reconnues = SuitesReconnuesStore(self._store._session_factory)
            self._reconnues.marquer_interrompus()
        return self._reconnues

    def start_reconnue(self, *, suite: str, model: str,
                       num_ctx: Optional[int] = None,
                       max_tokens: int = 4096) -> str:
        """Même exclusivité qu'un run de batterie : une seule chose tient
        la carte. Le contexte par défaut est celui que le catalogue sert
        déjà pour ce tag — un autre relancerait llama-server pour rien."""
        from backend.benchmark_suite.reconnues import SUITES

        if suite not in SUITES:
            raise ValueError(f"suite inconnue {suite!r} — connues : {sorted(SUITES)}")
        store = self.reconnues()
        with self._lock:
            if self._active_run_id is not None:
                raise BenchmarkAlreadyRunningError(
                    f"benchmark {self._active_run_id!r} is already running — "
                    "wait for it to finish or cancel it first")
            if _qualification_en_cours():
                raise BenchmarkAlreadyRunningError(
                    "une campagne de qualification tient la carte — attendre ou l'annuler")
            contexte = num_ctx or _contexte_servi(model)
            config = {"num_ctx": contexte, "max_tokens": max_tokens}
            run_id = store.creer(suite=suite, model=model, config=config)
            loop = self._ensure_loop()
            cancel_event = asyncio.Event()
            self._active_run_id = run_id
            self._cancel_event = cancel_event

        asyncio.run_coroutine_threadsafe(self._reconnue_et_liberer(
            run_id, suite, model, contexte, max_tokens, cancel_event), loop)
        return run_id

    async def _reconnue_et_liberer(self, run_id: str, suite: str, model: str,
                                   num_ctx: int, max_tokens: int,
                                   cancel_event: asyncio.Event) -> None:
        from backend.benchmark_suite.reconnues import SUITES
        from backend.benchmark_suite.runner import _ensure_backend
        from backend.benchmark_suite.schema import InferenceProfile
        from backend.connectors.inference_client import build_inference_client
        from backend.core.config import get_settings

        from backend.runtime.execution_lease import sous_bail
        from backend.runtime.planning_carte import laisser_passer

        store = self.reconnues()
        client = build_inference_client(get_settings(), timeout=180.0, default_num_ctx=num_ctx)
        # Un bail pour toute la suite, pas un par appel : τ² et Terminal-Bench
        # appellent le `/v1` de llama-server eux-mêmes, hors de ce client, et
        # sans bail un tour de chat sur un autre rôle basculerait le serveur
        # en pleine épreuve (§9.1). Entre deux appels de ToolCall-15 aussi,
        # une bascule fausserait les durées sans rien signaler.
        pile = AsyncExitStack()
        try:
            await laisser_passer(f"Un banc ({suite})", arret=cancel_event.is_set)
            await pile.enter_async_context(sous_bail(
                model, num_ctx=num_ctx, source="banc_reconnu", runtime_id="llamacpp"))
            await _ensure_backend(client, InferenceProfile(
                model=model, role=Role.ORCHESTRATOR, num_ctx=num_ctx))
            self._publish(BENCHMARK_RECONNUE_EVENTS["started"], {"run_id": run_id, "suite": suite,
                                                         "model": model})
            deja: list[dict[str, Any]] = []

            def progression(i: int, r: dict[str, Any]) -> None:
                deja.append(r)
                store.progresser(run_id, deja)
                self._publish(BENCHMARK_RECONNUE_EVENTS["progress"], {
                    "run_id": run_id, "index": i, "scenario": r["scenario"],
                    "statut": r["statut"]})

            resultat = await SUITES[suite](
                client, model, num_ctx=num_ctx, max_tokens=max_tokens,
                annule=cancel_event.is_set, progression=progression)
            status = "cancelled" if cancel_event.is_set() else "completed"
            store.terminer(run_id, status=status, resultat=resultat)
            self._publish(BENCHMARK_RECONNUE_EVENTS["completed"], {
                "run_id": run_id, "score": resultat.get("score"), "statut": status})
        except Exception as exc:  # noqa: BLE001 — consigné, pas propagé
            store.terminer(run_id, status="failed", error=f"{type(exc).__name__}: {exc}")
            # Sans cette publication, un banc qui échoue ne se terminait que
            # dans la base : le Cockpit ne recevait jamais de fin et son
            # opérateur restait en « tests » jusqu'au plafond.
            self._publish(BENCHMARK_RECONNUE_EVENTS["completed"], {
                "run_id": run_id, "score": None, "statut": "failed"})
        finally:
            await pile.aclose()
            await client.aclose()
            with self._lock:
                if self._active_run_id == run_id:
                    self._active_run_id = None
                    self._cancel_event = None

    # ── reading ──────────────────────────────────────────────────────

    def roles(self) -> list[dict[str, Any]]:
        from backend.benchmark_suite.profiles import profiles_for_role

        result = []
        for role in registry.all_roles():
            try:
                task_count = len(registry.load_role(role))
                task_hash = registry.task_set_hash(role)
                error = None
            except Exception as exc:
                task_count, task_hash, error = 0, "", str(exc)
            result.append({
                "role": role.value, "task_count": task_count, "task_set_hash": task_hash,
                "benchmark_version": BENCHMARK_VERSION, "error": error,
                "profiles": [
                    {
                        "model": p.model, "num_ctx": p.num_ctx, "think": p.think,
                        "max_tokens": p.max_tokens,
                        "reasoning_effort": p.reasoning_effort,
                        "reasoning_budget_tokens": p.reasoning_budget_tokens,
                    }
                    for p in profiles_for_role(role)
                ],
            })
        return result

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        return self._store.get_run(run_id)

    def get_tasks(self, run_id: str) -> list[dict[str, Any]]:
        return self._store.get_task_results(run_id)

    def history(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self._store.history(**kwargs)

    def compare(self, run_ids: list[str]) -> dict[str, Any]:
        return self._store.compare(run_ids)


def _contexte_servi(model: str) -> int:
    try:
        from backend.runtime.llamacpp_catalog import resolve_profile

        return int(resolve_profile(model, None).context)
    except Exception:
        return 32768


_engine: Optional[BenchmarkEngine] = None
_engine_lock = threading.Lock()


def get_benchmark_engine() -> BenchmarkEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = BenchmarkEngine()
        return _engine
