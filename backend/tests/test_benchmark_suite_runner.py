"""BenchmarkRunner: the end-to-end loop, faked at the client boundary
only — everything from telemetry through scoring to persistence runs for
real. Pins the behaviours the mission calls out explicitly: the run keeps
going after a task fails, load/warmup are measured apart from task
duration, cancellation stops between tasks (never mid-task), and three
runtime failures in a row trigger one reload, not a dead run.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.benchmark_suite import runner as runner_module
from backend.benchmark_suite.runner import BenchmarkRunner
from backend.benchmark_suite.schema import (
    InferenceProfile, Mode, Role, RunConfig, TaskOutcome, TaskSpec,
)
from backend.benchmark_suite.store import BenchmarkStore
from backend.connectors.llamacpp_client import LlamaCppUnavailableError
from backend.connectors.ollama_client import StreamChunk
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def store(tmp_path):
    engine = make_engine(str(tmp_path / "bench.db"))
    init_db(engine)
    return BenchmarkStore(make_session_factory(engine))


class _FakeClient:
    """chat_events answers from a per-call script; a script entry is
    either a list of StreamChunks or an exception instance to raise."""

    def __init__(self, script: list) -> None:
        self._script = script
        self.call_count = 0
        self.closed = False

    async def chat_events(self, model, messages, **kwargs):
        entry = self._script[min(self.call_count, len(self._script) - 1)]
        self.call_count += 1
        if isinstance(entry, Exception):
            raise entry
        for chunk in entry:
            yield chunk

    async def aclose(self):
        self.closed = True


def _task(task_id: str, step: int, *, timeout_s: float = 5.0) -> TaskSpec:
    return TaskSpec(
        id=task_id, role=Role.STANDARD, step=step, title=task_id, category="c",
        quick=True, validator="exact_match", validator_args={"expected": "paris"},
        prompt="what is the capital of france", timeout_s=timeout_s,
    )


def _config(run_id: str = "r1") -> RunConfig:
    return RunConfig(
        run_id=run_id, role=Role.STANDARD, mode=Mode.QUICK,
        profile=InferenceProfile(model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768),
        task_set_hash="hash1",
    )


@pytest.fixture(autouse=True)
def _patched_backend(monkeypatch):
    """Every test controls the client directly — no real llama-server, no
    real VRAM sampling."""
    monkeypatch.setattr(
        "backend.runtime.resources.vram_physique.occupation_physique_octets",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(runner_module, "_hardware_snapshot", lambda: {})


def _install_client(monkeypatch, client) -> None:
    monkeypatch.setattr(
        "backend.connectors.inference_client.build_inference_client",
        lambda *a, **k: client,
    )
    monkeypatch.setattr(runner_module, "_ensure_backend",
                        lambda client, profile: _async_result(("llamacpp", 0.1, None)))
    monkeypatch.setattr(runner_module, "_reload_backend", lambda profile: _async_none())
    monkeypatch.setattr(runner_module, "_warmup", lambda client, profile: _async_result(0.05))


async def _async_result(value):
    return value


async def _async_none():
    return None


async def test_runs_all_tasks_and_persists_each_result(monkeypatch, store):
    client = _FakeClient([[StreamChunk("content", "paris")]] * 3)
    _install_client(monkeypatch, client)
    tasks = [_task(f"t{i}", i) for i in range(1, 4)]

    summary = await BenchmarkRunner(store).run(_config(), tasks)

    assert summary.total_tasks == 3
    assert summary.global_pct == 100.0
    stored = store.get_task_results("r1")
    assert len(stored) == 3
    assert store.get_run("r1")["status"] == "completed"
    assert client.closed is True


async def test_load_and_warmup_are_recorded_on_the_first_task_only(monkeypatch, store):
    client = _FakeClient([[StreamChunk("content", "paris")]] * 2)
    _install_client(monkeypatch, client)
    tasks = [_task("t1", 1), _task("t2", 2)]

    await BenchmarkRunner(store).run(_config(), tasks)

    results = store.get_task_results("r1")
    assert results[0]["timings"]["load_s"] == 0.1
    assert results[0]["timings"]["warmup_s"] == 0.05
    assert results[1]["timings"]["load_s"] is None


async def test_a_task_timeout_does_not_stop_the_run(monkeypatch, store):
    async def _hangs(*a, **k):
        await asyncio.sleep(10)
        yield StreamChunk("content", "never")  # pragma: no cover

    class _HangingThenOkClient(_FakeClient):
        async def chat_events(self, model, messages, **kwargs):
            if self.call_count == 0:
                self.call_count += 1
                async for c in _hangs():
                    yield c
                return
            async for c in super().chat_events(model, messages, **kwargs):
                yield c

    client = _HangingThenOkClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    tasks = [_task("t1", 1, timeout_s=0.05), _task("t2", 2)]

    summary = await BenchmarkRunner(store).run(_config(), tasks)

    results = {r["task_id"]: r for r in store.get_task_results("r1")}
    assert results["t1"]["outcome"] == "timeout"
    assert results["t2"]["outcome"] == "ok"
    assert summary.timeouts == 1
    assert summary.total_tasks == 2


async def test_cancellation_stops_between_tasks(monkeypatch, store):
    client = _FakeClient([[StreamChunk("content", "paris")]] * 5)
    _install_client(monkeypatch, client)
    tasks = [_task(f"t{i}", i) for i in range(1, 5)]
    cancel_event = asyncio.Event()

    async def _run():
        return await BenchmarkRunner(store).run(_config(), tasks, cancel_event=cancel_event)

    # Cancel after the first task has been recorded, by racing a short sleep.
    async def _canceller():
        while len(store.get_task_results("r1")) < 1:
            await asyncio.sleep(0)
        cancel_event.set()

    summary, _ = await asyncio.gather(_run(), _canceller())

    assert store.get_run("r1")["status"] == "cancelled"
    assert len(store.get_task_results("r1")) < 4


async def test_three_consecutive_runtime_failures_trigger_one_reload(monkeypatch, store):
    failure = LlamaCppUnavailableError("server wedged")
    client = _FakeClient([failure, failure, failure, [StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    reload_calls = []
    monkeypatch.setattr(runner_module, "_reload_backend",
                        lambda profile: reload_calls.append(1) or _async_none())
    tasks = [_task(f"t{i}", i, timeout_s=1.0) for i in range(1, 5)]

    summary = await BenchmarkRunner(store).run(_config(), tasks)

    assert len(reload_calls) == 1
    outcomes = [r["outcome"] for r in store.get_task_results("r1")]
    assert outcomes == ["runtime_error", "runtime_error", "runtime_error", "ok"]
    assert summary.total_tasks == 4


class _CapturingClient(_FakeClient):
    """Like _FakeClient, but records the kwargs each chat_events call
    actually received — needed to verify what reaches the wire, not just
    what the profile/task objects say."""

    def __init__(self, script: list) -> None:
        super().__init__(script)
        self.received: list[dict] = []

    async def chat_events(self, model, messages, **kwargs):
        # La sonde de régime (§9.3 A-3) appelle le client après les tâches,
        # avec ses propres réglages fixes : ce ne sont pas les appels dont
        # ces tests vérifient le transport.
        from backend.benchmark_suite.regime import CONSIGNE

        if not (messages and messages[0].get("content") == CONSIGNE):
            self.received.append(kwargs)
        async for chunk in super().chat_events(model, messages, **kwargs):
            yield chunk


async def test_profile_max_tokens_reaches_the_client_when_task_does_not_override(monkeypatch, store):
    """Regression (2026-09-25): TaskSpec.max_tokens used to default to
    1024 unconditionally, so a profile's higher budget (2048/4096 for
    STANDARD/CODE/etc.) never took effect for any task that didn't set
    its own max_tokens in YAML. Fixed by making the field default to
    None, mirroring `think`'s own override pattern."""
    client = _CapturingClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    config = _config()
    config.profile = InferenceProfile(
        model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768, max_tokens=4096)
    task = _task("t1", 1)
    assert task.max_tokens is None  # not overridden by this task

    await BenchmarkRunner(store).run(config, [task])

    assert client.received[-1]["max_tokens"] == 4096


async def test_task_level_max_tokens_overrides_the_profile(monkeypatch, store):
    client = _CapturingClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    config = _config()
    config.profile = InferenceProfile(
        model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768, max_tokens=4096)
    task = TaskSpec(
        id="t1", role=Role.STANDARD, step=1, title="t1", category="c",
        quick=True, validator="exact_match", validator_args={"expected": "paris"},
        prompt="what is the capital of france", max_tokens=64,
    )

    await BenchmarkRunner(store).run(config, [task])

    assert client.received[-1]["max_tokens"] == 64


async def test_profile_reasoning_config_reaches_the_client(monkeypatch, store):
    """Phase 3: the mechanism the qwen38-27b/CODE reasoning-budget fix
    (profiles.py) relies on — a profile's reasoning_effort/
    reasoning_budget_tokens must reach chat_events unchanged, exactly
    like max_tokens already does, and independently of it (max_tokens
    stays the separate output ceiling)."""
    client = _CapturingClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    config = _config()
    config.profile = InferenceProfile(
        model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768,
        max_tokens=4096, reasoning_effort="medium", reasoning_budget_tokens=1800,
    )
    task = _task("t1", 1)

    await BenchmarkRunner(store).run(config, [task])

    received = client.received[-1]
    assert received["reasoning_effort"] == "medium"
    assert received["reasoning_budget_tokens"] == 1800
    assert received["max_tokens"] == 4096  # unaffected by the reasoning budget


async def test_profile_temperature_and_top_p_reach_the_client(monkeypatch, store):
    """Bug found 2026-09-26 while integrating a model whose card mandates
    non-greedy sampling: InferenceProfile.temperature/top_p existed but
    runner.py hardcoded temperature=0.0 at every call site and never read
    top_p at all — harmless only because every profile used until now
    also happened to want 0.0/None."""
    client = _CapturingClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)
    config = _config()
    config.profile = InferenceProfile(
        model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768,
        max_tokens=4096, temperature=1.0, top_p=0.95,
    )
    task = _task("t1", 1)

    await BenchmarkRunner(store).run(config, [task])

    received = client.received[-1]
    assert received["temperature"] == 1.0
    assert received["top_p"] == 0.95


async def test_a_validator_exception_is_not_confused_with_a_runtime_failure(monkeypatch, store):
    """A validator bug (or bad validator_args wiring) is this codebase's
    fault, never the model's — must land as VALIDATOR_ERROR, not
    RUNTIME_ERROR, and must not count against reliability_pct."""
    client = _FakeClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)

    def _broken_validate(*a, **k):
        raise KeyError("validator_args missing a required key")

    monkeypatch.setattr(runner_module, "validate", _broken_validate)
    task = _task("t1", 1)

    summary = await BenchmarkRunner(store).run(_config(), [task])

    result = store.get_task_results("r1")[0]
    assert result["outcome"] == "validator_error"
    assert summary.validator_errors == 1
    assert summary.reliability_pct == 100.0


async def test_finish_reason_length_is_preserved_and_not_forced_to_success(monkeypatch, store):
    """Phase 3 §4: finish_reason=length must survive into the stored
    telemetry untouched, and a task cut off mid-answer (empty content) at
    that point must not be scored as though it succeeded — this is the
    exact failure mode the qwen38-27b/CODE reasoning-budget fix targets,
    and this test pins that fixing the *cause* elsewhere never requires
    (or permits) softening how a length-cutoff is scored here."""
    client = _FakeClient([[
        StreamChunk("thinking", "reasoning that ate the whole budget"),
        StreamChunk("usage", "", data={
            "finish_reason": "length", "completion_tokens": 1800,
            "prompt_tokens": 50,
        }),
    ]])
    _install_client(monkeypatch, client)
    task = _task("t1", 1)

    await BenchmarkRunner(store).run(_config(), [task])

    result = store.get_task_results("r1")[0]
    assert result["timings"]["finish_reason"] == "length"
    assert result["outcome"] != "ok" or result["score"] < 0.999
    assert result["passed"] is False


async def test_timeout_detail_records_the_reasoning_config_in_flight(monkeypatch, store):
    """A wall-clock timeout during unbounded reasoning must be
    distinguishable from a stuck server after the fact — the config that
    was actually in flight is recorded in `detail` even though the
    cancelled call itself returns no telemetry."""
    async def _hangs(*a, **k):
        await asyncio.sleep(10)
        yield StreamChunk("content", "never")  # pragma: no cover

    class _HangingClient(_FakeClient):
        async def chat_events(self, model, messages, **kwargs):
            async for c in _hangs():
                yield c

    client = _HangingClient([])
    _install_client(monkeypatch, client)
    config = _config()
    config.profile = InferenceProfile(
        model="ornith-1.5-9b-192k", role=Role.STANDARD, num_ctx=32768,
        think=True, reasoning_budget_tokens=None,  # unbounded
    )
    task = _task("t1", 1, timeout_s=0.05)

    await BenchmarkRunner(store).run(config, [task])

    result = store.get_task_results("r1")[0]
    assert result["outcome"] == "timeout"
    assert result["detail"]["think"] is True
    assert result["detail"]["reasoning_budget_requested"] is None
    assert result["detail"]["likely_unbounded_reasoning_timeout"] is True


async def test_run_accepts_an_externally_supplied_client(monkeypatch, store):
    """A model served by an isolated, non-shared llama-server (no entry in
    config/models.yaml's catalog, e.g. the PrismML fork used for Bonsai2)
    must be runnable by passing an already-connected client — reusing the
    exact same task loop/scoring/persistence as every catalog-backed run,
    without going through build_inference_client/_ensure_backend's
    catalog lookup at all."""
    client = _CapturingClient([[StreamChunk("content", "paris")]])
    # Deliberately do NOT install this via _install_client/build_inference_
    # client — if the runner tried the normal catalog path for a
    # non-catalog model it would blow up, which is exactly what this test
    # must prove does not happen.
    task = _task("t1", 1)

    summary = await BenchmarkRunner(store).run(_config(), [task], client=client)

    assert summary.total_tasks == 1
    result = store.get_task_results("r1")[0]
    assert result["outcome"] == "ok"
    assert client.closed is True


async def test_llamacpp_runtime_config_is_recorded_on_the_run(monkeypatch, store):
    """HOS-2026-09-26 (mega-prompt §5e): a resolved LlamaCppProfile's
    gpu_layers/flash_attn/ctk/ctv must reach both the in-memory RunConfig
    and the persisted config_json — before this fix, _ensure_backend
    resolved them (to actually launch the server) and then threw them
    away, leaving two runs with different KV cache types indistinguishable
    in Evidence."""
    import types

    client = _FakeClient([[StreamChunk("content", "paris")]])
    monkeypatch.setattr(
        "backend.connectors.inference_client.build_inference_client",
        lambda *a, **k: client,
    )
    llama_profile = types.SimpleNamespace(
        gpu_layers=999, flash_attn="on", ctk="q8_0", ctv="q8_0",
    )
    monkeypatch.setattr(
        runner_module, "_ensure_backend",
        lambda client, profile: _async_result(("llamacpp", 0.1, llama_profile)),
    )

    config = _config()
    await BenchmarkRunner(store).run(config, [_task("t1", 1)])

    assert (config.gpu_layers, config.flash_attn, config.ctk, config.ctv) == (
        999, "on", "q8_0", "q8_0")

    persisted = store.get_run("r1")["config"]
    assert persisted["gpu_layers"] == 999
    assert persisted["flash_attn"] == "on"
    assert persisted["ctk"] == "q8_0"
    assert persisted["ctv"] == "q8_0"


async def test_llamacpp_runtime_config_stays_none_for_ollama_runs(monkeypatch, store):
    """The symmetric case: an Ollama-routed run has no llama.cpp launch
    config to record — None, not a fabricated default, per CLAUDE.md's
    NOT_MEASURED != 0."""
    client = _FakeClient([[StreamChunk("content", "paris")]])
    _install_client(monkeypatch, client)  # installs the "llamacpp", 0.1, None fake

    config = _config()
    await BenchmarkRunner(store).run(config, [_task("t1", 1)])

    assert (config.gpu_layers, config.flash_attn, config.ctk, config.ctv) == (
        None, None, None, None)
    persisted = store.get_run("r1")["config"]
    assert persisted["gpu_layers"] is None


async def test_a_run_that_fails_to_start_is_still_recorded(monkeypatch, store):
    client = _FakeClient([[StreamChunk("content", "paris")]])
    monkeypatch.setattr(
        "backend.connectors.inference_client.build_inference_client",
        lambda *a, **k: client,
    )

    async def _broken_ensure(client, profile):
        raise RuntimeError("model will not load")

    monkeypatch.setattr(runner_module, "_ensure_backend", _broken_ensure)

    with pytest.raises(RuntimeError):
        await BenchmarkRunner(store).run(_config(), [_task("t1", 1)])

    run = store.get_run("r1")
    assert run is not None
    assert run["status"] == "failed"
    assert "model will not load" in run["error"]
