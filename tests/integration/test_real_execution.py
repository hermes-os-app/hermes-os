"""Integration tests for real execution (R-001).

These are the counterpart to the hermetic unit suites: they talk to an actual
runtime and an actual MCP server, and they exist to catch the specific failure
the RC2 audit found — a pipeline that reported success without doing any work.

Rewritten on 2026-12-23 (audit F10). The real inference went through Ollama, which
no longer serves anything here (llama.cpp since 2026-09): those tests skipped or,
when Ollama answered, loaded whichever tag had the shortest name. They now ask for
the card (``carte_tenue``) and skip with the reason when it is taken. The autonomous
pipeline runs against a fake model: what it checks is the reporting, and Hermes
Agent, not Ollama, has been the default runtime since HOS-085.

The assertions are chosen to be impossible to satisfy by fabrication:

* a reported duration must track the wall clock (a generated number does not);
* identical requests must produce a *deterministic* success (the old code flipped
  a weighted coin);
* the runtime named in the report must be the one that answered;
* with the runtime removed, the task must fail — not succeed with an invention.
"""

from __future__ import annotations

import asyncio
import collections
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from backend.execution.task_executor import RealTaskExecutor, RuntimeUnavailableError

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The smallest text model served here: 2.5 GiB on the card, which `carte_tenue` has checked are free.
MODELE = "lfm3-1.7b-agents"
PROMPT = "Reply with exactly the word: OK"


class _Task:
    """Minimal stand-in for TaskExecution — only what the executor reads."""

    def __init__(self, title: str = PROMPT) -> None:
        self.task_id = "it-task"
        self.node_id = "it-node"
        self.title = title
        self.assigned_agent = "coder"
        self.assigned_runtime = "ollama"
        self.assigned_skills: list[str] = []
        self.assigned_tools: list[str] = []


# ── The executor drives a real runtime ────────────────────────────────


@pytest.fixture(scope="class")
def inference(carte_tenue):
    """One real inference for the four tests: each reads a different measurement of it."""
    executor = RealTaskExecutor(default_model=MODELE)
    try:
        started = time.perf_counter()
        outcome = executor.execute(_Task(), None)
        return outcome, (time.perf_counter() - started) * 1000, executor.get_stats()
    finally:
        executor.close()


class TestRealInference:
    def test_produces_a_real_completion(self, inference):
        outcome, _, _ = inference
        assert outcome.result.strip(), "a real runtime must return non-empty content"
        assert outcome.completion_chars == len(outcome.result)
        assert outcome.model == MODELE, "the model that served the request must be recorded"
        assert outcome.metadata["provider"] == outcome.runtime_id

    def test_duration_is_measured_not_generated(self, inference):
        """The old code reported random.uniform(500, 5000) regardless of work."""
        outcome, wall_ms, _ = inference
        assert outcome.duration_ms > 0
        # Within 35% of wall clock: a fabricated number would not correlate.
        assert abs(outcome.duration_ms - wall_ms) / wall_ms < 0.35, (
            f"reported {outcome.duration_ms:.0f}ms vs wall {wall_ms:.0f}ms"
        )

    def test_tokens_are_counted(self, inference):
        outcome, _, _ = inference
        assert outcome.completion_tokens > 0
        assert outcome.prompt_tokens > 0
        assert outcome.metadata["token_counts"] in {"reported", "estimated"}

    def test_stats_reflect_real_executions(self, inference):
        _, _, stats = inference
        assert stats["executions"] == 1
        assert stats["failures"] == 0
        assert stats["avg_duration_ms"] > 0
        assert stats["simulated"] is False


# ── Honest failure, no dependency required ───────────────────────────


class TestHonestFailure:
    """These need no runtime: they assert that *absence* of one is reported."""

    def test_unreachable_runtime_raises(self):
        async def refused(**_kwargs):
            raise ConnectionError("connection refused")

        executor = RealTaskExecutor(chat=refused)
        try:
            with pytest.raises(RuntimeUnavailableError) as exc:
                executor.execute(_Task(), None)
        finally:
            executor.close()
        assert "could not execute" in str(exc.value)

    def test_empty_completion_is_a_failure_not_a_success(self):
        """A runtime that answers with nothing has not done the work."""

        async def silent(**_kwargs):
            return ""

        executor = RealTaskExecutor(chat=silent)
        try:
            with pytest.raises(RuntimeUnavailableError, match="empty completion"):
                executor.execute(_Task(), None)
        finally:
            executor.close()

    def test_failures_are_counted(self):
        async def refused(**_kwargs):
            raise ConnectionError("nope")

        executor = RealTaskExecutor(chat=refused)
        try:
            for _ in range(3):
                with pytest.raises(RuntimeUnavailableError):
                    executor.execute(_Task(), None)
            stats = executor.get_stats()
        finally:
            executor.close()
        assert stats["failures"] == 3
        assert stats["executions"] == 0

    def test_mission_task_fails_when_runtime_is_down(self):
        """MissionExecutor must fail the task, not invent a result.

        HOS-069: a RuntimeUnavailableError now retries (bounded by
        ExecutionMeta.max_retries_per_task) before failing, instead of
        failing on the very first attempt — the same node_execution.py
        drives (``while task.status == PENDING: execute_task(...)``). The
        runtime here never recovers, so this still ends in FAILED with no
        fabricated result; it just takes the configured number of attempts
        to get there instead of one.
        """
        from backend.execution.execution_models import (
            ExecutionMeta,
            TaskExecution,
            TaskExecutionStatus,
        )
        from backend.execution.mission_executor import MissionExecutor

        async def refused(**_kwargs):
            raise ConnectionError("connection refused")

        executor = RealTaskExecutor(chat=refused)
        engine = MissionExecutor(task_executor=executor)
        try:
            meta = ExecutionMeta(mission_id="m-down", user_goal="anything")
            task = TaskExecution(task_id="t0", node_id="n0", title="do a thing")
            sm = engine.prepare(meta, [task])
            result = engine.execute_task(sm, "t0")
            while task.status == TaskExecutionStatus.PENDING:
                result = engine.execute_task(sm, "t0")
        finally:
            executor.close()

        assert result["runtime_available"] is False
        assert task.status == TaskExecutionStatus.FAILED
        assert task.result is None, "a failed task must carry no fabricated result"
        assert task.errors


# ── Model Intelligence feedback seam (HOS-065) ───────────────────────
#
# _make_task_executor (backend/core/bootstrap/service_registry.py) wires
# model_for/on_execution to AdaptiveRouter/ModelProfiler so a real task
# execution both picks its model through Model Intelligence and feeds its
# measured outcome back — previously nothing in the mission/task pipeline
# consulted the recommender, and the only thing that ever "trained" the
# profiler (BenchmarkScheduler) fabricated every number with
# random.uniform() and never persisted them. These are hermetic: only the
# wiring contract is under test, not the real router/profiler.


class TestModelIntelligenceFeedback:
    def test_reports_success_with_measured_telemetry(self):
        # Réécrit le 2026-10-08 : le profileur ne reçoit plus que des jetons
        # générés *mesurés* (backend/tests/test_debit_mesure_au_profileur.py).
        # Une chaîne nue n'en porte aucun ; la télémétrie mesurée vient des
        # métadonnées du runtime, comme pour un vrai tour d'agent.
        from backend.ral.capabilities import ChatResponse

        async def fake_chat(**_kwargs):
            return ChatResponse(content="a real completion",
                                metadata={"prompt_tokens": 12, "completion_tokens": 3})

        calls = []
        executor = RealTaskExecutor(
            chat=fake_chat,
            on_execution=lambda task, model, duration_ms, tokens, success: calls.append(
                (task.task_id, model, duration_ms, tokens, success)
            ),
        )
        try:
            executor.execute(_Task(), None)
        finally:
            executor.close()

        assert len(calls) == 1
        task_id, model, duration_ms, tokens, success = calls[0]
        assert task_id == "it-task"
        assert model
        assert duration_ms > 0
        assert tokens == 3
        assert success is True

    def test_reports_failure_with_zero_tokens(self):
        async def refused(**_kwargs):
            raise ConnectionError("nope")

        calls = []
        executor = RealTaskExecutor(
            chat=refused,
            on_execution=lambda task, model, duration_ms, tokens, success: calls.append(
                (model, tokens, success)
            ),
        )
        try:
            with pytest.raises(RuntimeUnavailableError):
                executor.execute(_Task(), None)
        finally:
            executor.close()

        assert len(calls) == 1
        model, tokens, success = calls[0]
        assert tokens == 0
        assert success is False

    def test_on_execution_failure_does_not_break_a_successful_task(self):
        """A broken feedback callback must not corrupt the real result —
        the same "must never fail work" discipline as _emit."""

        async def fake_chat(**_kwargs):
            return "ok"

        def broken_feedback(*_args):
            raise RuntimeError("boom")

        executor = RealTaskExecutor(chat=fake_chat, on_execution=broken_feedback)
        try:
            outcome = executor.execute(_Task(), None)
        finally:
            executor.close()
        assert outcome.result == "ok"

    def test_model_for_selects_the_model_actually_used(self):
        """model_for is the seam _make_task_executor uses to ask
        AdaptiveRouter which model to use — this confirms the resolved
        choice is the one that reaches the runtime call, not just computed
        and discarded (the defect model.py's RuntimeRecommender had)."""
        seen_models = []

        async def fake_chat(*, messages, model, num_ctx=None):
            seen_models.append(model)
            return "ok"

        executor = RealTaskExecutor(chat=fake_chat, model_for=lambda task: "picked-model:1b")
        try:
            outcome = executor.execute(_Task(), None)
        finally:
            executor.close()
        assert seen_models == ["picked-model:1b"]
        assert outcome.model == "picked-model:1b"

    def test_num_ctx_for_reaches_the_runtime_call(self):
        """num_ctx_for (HOS-065C) is the seam _make_task_executor uses to
        ask AdaptiveRouter for the model's real, benchmarked context window
        — this confirms the resolved value reaches the chat call, not just
        computed and discarded (the same defect class model_for fixed for
        the model choice itself)."""
        seen_ctx = []

        async def fake_chat(*, messages, model, num_ctx=None):
            seen_ctx.append(num_ctx)
            return "ok"

        executor = RealTaskExecutor(chat=fake_chat, num_ctx_for=lambda task: 24576)
        try:
            executor.execute(_Task(), None)
        finally:
            executor.close()
        assert seen_ctx == [24576]

    def test_num_ctx_for_defaulting_to_none_does_not_break_execution(self):
        """No num_ctx_for injected (every caller before this pass, and
        still every test that doesn't explicitly opt in) must keep working
        exactly as before — None reaches the chat call, same as always."""
        seen_ctx = []

        async def fake_chat(*, messages, model, num_ctx=None):
            seen_ctx.append(num_ctx)
            return "ok"

        executor = RealTaskExecutor(chat=fake_chat)
        try:
            outcome = executor.execute(_Task(), None)
        finally:
            executor.close()
        assert seen_ctx == [None]
        assert outcome.result == "ok"



# ── MCP performs real communication ──────────────────────────────────


class TestMCPTransport:
    """connect() must mean connected."""

    @pytest.mark.parametrize(
        "host,port",
        [("127.0.0.1", 59999), ("169.254.169.254", 80), ("does-not-exist.invalid", 80)],
    )
    def test_unreachable_server_is_not_reported_connected(self, host, port):
        from backend.tools.mcp.mcp_client import MCPClient
        from backend.tools.mcp.mcp_models import MCPServer, MCPStatus, MCPTransport
        from backend.tools.mcp.mcp_registry import MCPRegistry

        server = MCPServer(name="probe", host=host, port=port,
                           transport=MCPTransport.HTTP)
        client = MCPClient(MCPRegistry())

        assert client.connect(server) is False
        assert server.status == MCPStatus.ERROR
        assert server.error, "the failure reason must be recorded"
        assert server.connected_at is None

    def test_call_on_a_dead_server_fails(self):
        from backend.tools.mcp.mcp_client import MCPClient
        from backend.tools.mcp.mcp_models import (
            MCPServer,
            MCPStatus,
            MCPTool,
            MCPTransport,
        )
        from backend.tools.mcp.mcp_registry import MCPRegistry

        server = MCPServer(name="dead", host="127.0.0.1", port=59999,
                           transport=MCPTransport.HTTP,
                           status=MCPStatus.CONNECTED)
        tool = MCPTool(server_id=server.id, name="anything")
        call = MCPClient(MCPRegistry()).call(tool, server, {})

        assert call.success is False
        assert call.error
        assert call.result in (None, {}, {} if call.result == {} else None)

    def test_connects_to_a_real_mcp_server(self):
        """Boot Hermes' own MCP server and complete a real handshake."""
        jeton_du_test = "jeton-jetable-test-mcp"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        process = subprocess.Popen(  # noqa: S603 - fixed argv, test-only
            [sys.executable, "-m", "uvicorn", "backend.main:app",
             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, shell=False,
            # Le serveur exige désormais un jeton (HTTP 401 sans lui) : un
            # jeton jetable pour ce processus, jamais le vrai.
            # Ce processus échappe à la garde de `conftest.py` : sans moteur à lancer, il ne chargera aucun modèle.
            env={**os.environ, "HERMES_API_TOKEN": jeton_du_test, "LLAMACPP_BINARY": "/nonexistent/llama-server"},
        )
        # Nothing read process.stdout during normal operation (only on the
        # failure branch below, reached after the process had already exited).
        # subprocess.PIPE gives the child a small OS buffer; once cumulative
        # log output filled it, the child's next write() to stdout blocked
        # indefinitely — inline with request handling — which is what turned
        # a real MCP handshake into a TimeoutError with the server sitting
        # there alive but unresponsive. Same bug, same fix, as
        # backend/tests/test_smoke_live_server.py: drain continuously.
        output_tail: collections.deque = collections.deque(maxlen=200)

        def _drain() -> None:
            if process.stdout is None:
                return
            for line in process.stdout:
                output_tail.append(line)

        threading.Thread(target=_drain, daemon=True).start()
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail(f"server exited: {''.join(output_tail)[:800]}")
                try:
                    with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/health", timeout=2) as r:
                        if r.status == 200:
                            break
                except Exception:
                    time.sleep(0.5)
            else:
                pytest.fail("MCP host server never became ready")

            from backend.tools.mcp.mcp_client import MCPClient
            from backend.tools.mcp.mcp_models import (
                MCPServer,
                MCPStatus,
                MCPTransport,
            )
            from backend.tools.mcp.mcp_registry import MCPRegistry

            server = MCPServer(name="hermes-self", host="localhost", port=port,
                               transport=MCPTransport.HTTP)
            def avec_jeton(requete, timeout):
                requete.add_header("Authorization", f"Bearer {jeton_du_test}")
                return urllib.request.urlopen(requete, timeout=timeout)

            connected = MCPClient(MCPRegistry(), opener=avec_jeton).connect(server)

            assert connected is True, f"handshake failed: {server.error}"
            assert server.status == MCPStatus.CONNECTED
            assert server.connected_at is not None
            assert not server.error
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:  # pragma: no cover
                process.kill()
