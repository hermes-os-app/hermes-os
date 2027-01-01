"""Model Evidence: a projection over benchmark_suite_run/task_result, never
a second store. Guards the exact bugs the CLAUDE.md ethos names — an
absent run must read as NOT_MEASURED (None), never as a zeroed-out
Evidence, and a run's own real telemetry must survive the projection.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite.evidence import (
    QualificationStatus, evidence_for, latest_evidence,
)
from backend.benchmark_suite.schema import (
    InferenceProfile, Mode, Role, RunConfig, TaskOutcome, TaskResult,
    TaskSpec, TelemetrySample,
)
from backend.benchmark_suite.scoring import score_run
from backend.benchmark_suite.store import BenchmarkStore, new_run_id
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def db(tmp_path):
    engine = make_engine(str(tmp_path / "bench.db"))
    init_db(engine)
    return make_session_factory(engine)


@pytest.fixture
def store(db):
    return BenchmarkStore(db)


def _task(task_id: str, step: int) -> TaskSpec:
    return TaskSpec(id=task_id, role=Role.CODE, step=step, title="t",
                    category="c", quick=True, validator="exact_match",
                    expected="ok")


def _result(task: TaskSpec, *, score: float = 1.0,
            outcome: TaskOutcome = TaskOutcome.OK) -> TaskResult:
    return TaskResult(
        task=task, outcome=outcome, score=score, passed=score >= 0.999,
        output_text="ok",
        telemetry=TelemetrySample(
            duration_s=2.0, ttft_s=0.3, input_tokens=100, output_tokens=50,
            prompt_tokens_per_s=300.0, generation_tokens_per_s=25.0,
            vram_peak_mb=13500, ram_peak_mb=200, gpu_util_pct=88.0,
        ),
        started_at=1.0, finished_at=3.0,
    )


def _completed_run(store: BenchmarkStore, *, model: str = "gpt-oss-20b-128k",
                    role: Role = Role.CODE, task_set_hash: str = "hash1",
                    run_id: str | None = None) -> str:
    run_id = run_id or new_run_id()
    config = RunConfig(
        run_id=run_id, role=role, mode=Mode.QUICK,
        profile=InferenceProfile(model=model, role=role, num_ctx=65536),
        task_set_hash=task_set_hash, runtime="llamacpp",
    )
    store.create_run(config, hardware={"gpu": "RX 6800"})
    tasks = [_task("t1", 1), _task("t2", 2)]
    results = [_result(t) for t in tasks]
    for task, result in zip(tasks, results):
        store.record_task_result(run_id, result)
    summary = score_run(run_id, results)
    store.finish_run(run_id, status="completed", summary=summary)
    return run_id


def test_no_run_means_not_measured_not_a_zeroed_evidence(store):
    assert evidence_for(store, model="ghost-model", role="code") is None


def test_evidence_runtime_config_carries_llamacpp_launch_config(store):
    """HOS-2026-09-26 (mega-prompt §5e): gpu_layers/flash_attn/ctk/ctv on
    RunConfig must survive the store round-trip into
    ModelEvidence.runtime_config — the whole point of recording them is so
    a later comparison of two runs can see they used different KV cache
    types, not just that both happened to be llamacpp."""
    run_id = new_run_id()
    config = RunConfig(
        run_id=run_id, role=Role.CODE, mode=Mode.QUICK,
        profile=InferenceProfile(model="gpt-oss-20b-128k", role=Role.CODE, num_ctx=65536),
        task_set_hash="hash1", runtime="llamacpp",
        gpu_layers=999, flash_attn="on", ctk="q8_0", ctv="q8_0",
    )
    store.create_run(config, hardware={"gpu": "RX 6800"})
    tasks = [_task("t1", 1)]
    results = [_result(t) for t in tasks]
    store.record_task_result(run_id, results[0])
    store.finish_run(run_id, status="completed", summary=score_run(run_id, results))

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev is not None
    assert ev.runtime_config["gpu_layers"] == 999
    assert ev.runtime_config["flash_attn"] == "on"
    assert ev.runtime_config["ctk"] == "q8_0"
    assert ev.runtime_config["ctv"] == "q8_0"


def test_evidence_for_reflects_the_real_run(store):
    run_id = _completed_run(store)

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev is not None
    assert ev.run_id == run_id
    assert ev.model == "gpt-oss-20b-128k"
    assert ev.role == "code"
    assert ev.task_set_hash == "hash1"
    assert ev.global_pct == 100.0
    assert ev.reliability_pct == 100.0
    assert ev.total_tasks == 2
    assert ev.qualification_status == QualificationStatus.MEASURED


def test_evidence_reduces_real_telemetry_not_fabricated(store):
    _completed_run(store)

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev.duration_s == pytest.approx(2.0)
    assert ev.ttft_s == pytest.approx(0.3)
    assert ev.prompt_tokens == 200  # summed, not averaged
    assert ev.output_tokens == 100
    assert ev.generation_tps == pytest.approx(25.0)
    assert ev.vram_peak_mb == 13500  # max, not mean
    assert ev.gpu_util_pct == pytest.approx(88.0)


def test_evidence_for_ignores_running_and_failed_runs(store):
    config = RunConfig(
        run_id="still-running", role=Role.CODE, mode=Mode.QUICK,
        profile=InferenceProfile(model="gpt-oss-20b-128k", role=Role.CODE, num_ctx=65536),
        task_set_hash="hash1", runtime="llamacpp",
    )
    store.create_run(config, hardware={})
    store.finish_run("still-running", status="failed", summary=None, error="boom")

    assert evidence_for(store, model="gpt-oss-20b-128k", role="code") is None


def test_evidence_for_picks_the_most_recent_completed_run(store):
    _completed_run(store, run_id="r1")
    newer = _completed_run(store, run_id="r2")

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev.run_id == newer


def test_latest_evidence_one_entry_per_model_role_pair(store):
    _completed_run(store, model="gpt-oss-20b-128k", role=Role.CODE)
    _completed_run(store, model="qwen3.8-27b-iq3s-64k", role=Role.CODE)
    _completed_run(store, model="gpt-oss-20b-128k", role=Role.REASONING)

    entries = latest_evidence(store, role="code")

    assert {e.model for e in entries} == {"gpt-oss-20b-128k", "qwen3.8-27b-iq3s-64k"}
    assert all(e.role == "code" for e in entries)


def test_un_run_anterieur_au_lot_a_n_a_ni_energie_ni_regime(store):
    """§9.3 Lot A : l'absence de capteur ou de sonde se lit `None`, jamais
    un modèle à 0 J/jeton ou un régime « stable » par défaut."""
    _completed_run(store)

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev.joules_per_output_token is None
    assert ev.mbu is None
    assert ev.regime_tps is None and ev.regime_stable is None
    assert ev.repli_suspect is None


def test_l_energie_le_mbu_et_le_regime_traversent_la_projection(store):
    run_id = new_run_id()
    config = RunConfig(
        run_id=run_id, role=Role.CODE, mode=Mode.QUICK,
        profile=InferenceProfile(model="gpt-oss-20b-128k", role=Role.CODE, num_ctx=65536),
        task_set_hash="h", runtime="llamacpp",
    )
    store.create_run(config, hardware={"gpu": "RX 6800"})
    results = []
    for i, (jpt, m) in enumerate([(2.0, 0.30), (4.0, 0.40)]):
        r = _result(_task(f"t{i}", i + 1))
        r.telemetry.joules_per_output_token = jpt
        r.telemetry.power_avg_w = 180.0
        r.telemetry.mbu = m
        store.record_task_result(run_id, r)
        results.append(r)
    store.set_efficacite(run_id, {
        "stable": True, "cv": 0.01, "generation_tps": 66.9,
        "joules_per_output_token": 2.7, "mbu": 0.34, "repli_suspect": False,
    })
    store.finish_run(run_id, status="completed", summary=score_run(run_id, results))

    ev = evidence_for(store, model="gpt-oss-20b-128k", role="code")

    assert ev.joules_per_output_token == pytest.approx(3.0)
    assert ev.mbu == pytest.approx(0.35)
    assert ev.power_avg_w == pytest.approx(180.0)
    assert ev.regime_tps == 66.9 and ev.regime_stable is True
    assert ev.regime_mbu == 0.34 and ev.repli_suspect is False
    # Le débit que le routeur retient reste celui des tâches réelles.
    assert ev.generation_tps == pytest.approx(25.0)
    # Le relevé matériel d'origine n'est pas écrasé par la sonde.
    assert store.get_run(run_id)["hardware"]["gpu"] == "RX 6800"
