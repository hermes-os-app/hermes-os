"""Persistence for the Benchmark Suite — new tables in the same SQLite
database everything else in backend/memory/ uses (not a second database:
see CLAUDE.md's "duplication du runtime... seconde base de donnees sans
necessite").

Two tables, one relationship: a run's aggregate scores and config, and
each task's full input → output → expected → score → timings → error, so
a run stays auditable after the process restarts — never just a number
with the evidence thrown away.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict
from typing import Any, Optional

from sqlalchemy import Float, Integer, String, Text, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.benchmark_suite.schema import (
    InferenceProfile, Mode, RunConfig, RunSummary, Role, TaskOutcome,
    TaskResult, TaskSpec,
)
from backend.memory.db import Base


class BenchmarkRunRow(Base):
    __tablename__ = "benchmark_suite_run"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(200), index=True)
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    runtime: Mapped[str] = mapped_column(String(16), default="")
    quantization: Mapped[str] = mapped_column(String(32), default="")
    benchmark_version: Mapped[str] = mapped_column(String(16), default="")
    task_set_hash: Mapped[str] = mapped_column(String(64), default="")
    config_json: Mapped[str] = mapped_column(Text, default="{}")
    scores_json: Mapped[str] = mapped_column(Text, default="{}")
    hardware_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[float] = mapped_column(Float, default=0.0)
    finished_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class BenchmarkTaskResultRow(Base):
    __tablename__ = "benchmark_suite_task_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    task_id: Mapped[str] = mapped_column(String(120))
    step: Mapped[int] = mapped_column(Integer)
    difficulty: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(64), default="")
    outcome: Mapped[str] = mapped_column(String(24))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    passed: Mapped[bool] = mapped_column(default=False)
    input_json: Mapped[str] = mapped_column(Text, default="null")
    output_text: Mapped[str] = mapped_column(Text, default="")
    expected_json: Mapped[str] = mapped_column(Text, default="null")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    timings_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[float] = mapped_column(Float, default=0.0)
    finished_at: Mapped[float] = mapped_column(Float, default=0.0)


#: Raw output/reasoning kept for audit, but capped — a run of 32 tasks
#: against a verbose reasoning model must not turn one row into megabytes.
_MAX_OUTPUT_CHARS = 8192


class BenchmarkStore:
    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.core.config import get_settings
            from backend.memory.db import init_db, make_engine, make_session_factory

            engine = make_engine(get_settings().sqlite_path)
            init_db(engine)
            session_factory = make_session_factory(engine)
        self._session_factory = session_factory
        self._lock = threading.RLock()

    # ── writing ──────────────────────────────────────────────────────

    def create_run(self, config: RunConfig, *, hardware: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            db.add(BenchmarkRunRow(
                run_id=config.run_id, role=config.role.value,
                model=config.profile.model, mode=config.mode.value,
                status="running", runtime=config.runtime,
                quantization=config.quantization,
                benchmark_version=config.benchmark_version,
                task_set_hash=config.task_set_hash,
                config_json=json.dumps(_config_to_dict(config), default=str),
                hardware_json=json.dumps(hardware, default=str),
                started_at=time.time(),
            ))
            db.commit()

    def record_task_result(self, run_id: str, result: TaskResult) -> None:
        """Written immediately after each task — an interrupted run keeps
        whatever it already measured, the same lesson agentic_probe's
        module docstring names for a lost benchmark."""
        output = result.output_text[:_MAX_OUTPUT_CHARS]
        with self._lock, self._session_factory() as db:
            db.add(BenchmarkTaskResultRow(
                run_id=run_id, task_id=result.task.id, step=result.task.step,
                difficulty=result.task.difficulty.value,
                category=result.task.category,
                outcome=result.outcome.value, score=result.score, passed=result.passed,
                input_json=json.dumps(_task_input(result.task), default=str),
                output_text=output,
                expected_json=json.dumps(result.task.expected, default=str),
                detail_json=json.dumps(result.detail, default=str),
                timings_json=json.dumps(asdict(result.telemetry), default=str),
                error=result.error,
                started_at=result.started_at, finished_at=result.finished_at,
            ))
            db.commit()

    def set_runtime(self, run_id: str, runtime: str) -> None:
        """Backend resolution (llamacpp vs ollama) happens after
        create_run has already written the row — the run must exist in
        history even if resolving the backend is what fails."""
        with self._lock, self._session_factory() as db:
            row = db.get(BenchmarkRunRow, run_id)
            if row is not None:
                row.runtime = runtime
                db.commit()

    def set_llamacpp_runtime_config(
        self, run_id: str, *, gpu_layers: int, flash_attn: str, ctk: str, ctv: str,
    ) -> None:
        """Same timing constraint as `set_runtime`: the llama.cpp launch
        config (HOS-2026-09-26, mega-prompt §5e) is only known once
        `_ensure_backend` resolves it, which is after `create_run` already
        serialized `config_json` — patched in here rather than delaying
        `create_run`, for the same crash-safety reason `set_runtime`
        exists as its own call."""
        with self._lock, self._session_factory() as db:
            row = db.get(BenchmarkRunRow, run_id)
            if row is None:
                return
            config = json.loads(row.config_json or "{}")
            config.update({
                "gpu_layers": gpu_layers, "flash_attn": flash_attn,
                "ctk": ctk, "ctv": ctv,
            })
            row.config_json = json.dumps(config, default=str)
            db.commit()

    def set_efficacite(self, run_id: str, efficacite: dict[str, Any]) -> None:
        """§9.3 A-2/A-3 : poids actifs, MBU, débit et énergie en régime.
        Rangé dans `hardware` parce que c'est une mesure de la machine
        servant ce modèle, pas une note du modèle — et sans migration."""
        with self._lock, self._session_factory() as db:
            row = db.get(BenchmarkRunRow, run_id)
            if row is None:
                return
            hardware = json.loads(row.hardware_json or "{}")
            hardware["efficacite"] = efficacite
            row.hardware_json = json.dumps(hardware, default=str)
            db.commit()

    def finish_run(self, run_id: str, *, status: str, summary: Optional[RunSummary],
                   error: str = "") -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(BenchmarkRunRow, run_id)
            if row is None:
                return
            row.status = status
            row.finished_at = time.time()
            row.error = error
            if summary is not None:
                row.scores_json = json.dumps(_summary_to_dict(summary))
            db.commit()

    def mark_interrupted_runs(self) -> int:
        """Called at process startup — a run still ``running`` in the
        store when a new process starts means the process that owned it
        died. Same reasoning as backend/runs/reconciliation.py's
        `reconcilier`: a run whose carrier process is gone gets marked, on
        the evidence that the process disappeared, never on a timeout."""
        with self._lock, self._session_factory() as db:
            rows = list(db.execute(
                select(BenchmarkRunRow).where(BenchmarkRunRow.status == "running")
            ).scalars())
            for row in rows:
                row.status = "interrupted"
                row.finished_at = row.finished_at or time.time()
            db.commit()
            return len(rows)

    # ── reading ──────────────────────────────────────────────────────

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(BenchmarkRunRow, run_id)
            return _run_to_dict(row) if row is not None else None

    def get_task_results(self, run_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            rows = db.execute(
                select(BenchmarkTaskResultRow)
                .where(BenchmarkTaskResultRow.run_id == run_id)
                .order_by(BenchmarkTaskResultRow.step, BenchmarkTaskResultRow.id)
            ).scalars()
            return [_task_result_to_dict(r) for r in rows]

    def history(self, *, role: Optional[str] = None, model: Optional[str] = None,
               mode: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            stmt = select(BenchmarkRunRow).order_by(BenchmarkRunRow.started_at.desc())
            if role:
                stmt = stmt.where(BenchmarkRunRow.role == role)
            if model:
                stmt = stmt.where(BenchmarkRunRow.model == model)
            if mode:
                stmt = stmt.where(BenchmarkRunRow.mode == mode)
            rows = db.execute(stmt.limit(limit)).scalars()
            return [_run_to_dict(r) for r in rows]

    def compare(self, run_ids: list[str]) -> dict[str, Any]:
        runs = [self.get_run(rid) for rid in run_ids]
        found = [r for r in runs if r is not None]
        hashes = {r["task_set_hash"] for r in found if r.get("task_set_hash")}
        return {
            "runs": found,
            "missing": [rid for rid, r in zip(run_ids, runs) if r is None],
            "comparable": len(hashes) <= 1,
            "warning": (
                None if len(hashes) <= 1 else
                "les runs comparés n'utilisent pas le même task_set_hash — "
                "la comparaison porte sur des batteries différentes"
            ),
        }

    def forget_run(self, run_id: str) -> None:
        with self._lock, self._session_factory() as db:
            db.execute(delete(BenchmarkTaskResultRow).where(
                BenchmarkTaskResultRow.run_id == run_id))
            db.execute(delete(BenchmarkRunRow).where(BenchmarkRunRow.run_id == run_id))
            db.commit()


def new_run_id() -> str:
    return f"bench_{uuid.uuid4().hex[:12]}"


def _config_to_dict(config: RunConfig) -> dict[str, Any]:
    return {
        "run_id": config.run_id, "role": config.role.value, "mode": config.mode.value,
        "profile": asdict(config.profile) | {"role": config.profile.role.value},
        "quantization": config.quantization,
        "benchmark_version": config.benchmark_version,
        "task_set_hash": config.task_set_hash,
        "runtime": config.runtime, "request_source": config.request_source,
        "gpu_layers": config.gpu_layers, "flash_attn": config.flash_attn,
        "ctk": config.ctk, "ctv": config.ctv,
    }


def _task_input(task: TaskSpec) -> dict[str, Any]:
    return {"prompt": task.prompt, "messages": task.messages, "world": task.world,
            "image": task.image}


def _summary_to_dict(summary: RunSummary) -> dict[str, Any]:
    return {
        "easy_pct": summary.easy_pct, "medium_pct": summary.medium_pct,
        "hard_pct": summary.hard_pct, "expert_pct": summary.expert_pct,
        "global_pct": summary.global_pct, "quality_pct": summary.quality_pct,
        "reliability_pct": summary.reliability_pct, "frontier": summary.frontier,
        "sustained_frontier": summary.sustained_frontier,
        "peak_frontier": summary.peak_frontier,
        "operational_pct": summary.operational_pct,
        "timeouts": summary.timeouts, "oom": summary.oom,
        "invalid_outputs": summary.invalid_outputs,
        "runtime_failures": summary.runtime_failures,
        "validator_errors": summary.validator_errors, "total_tasks": summary.total_tasks,
        "steps": [
            {"step": s.step, "difficulty": s.difficulty.value, "pass_rate": s.pass_rate,
             "mean_score": s.mean_score, "task_count": s.task_count}
            for s in summary.steps
        ],
    }


def _run_to_dict(row: BenchmarkRunRow) -> dict[str, Any]:
    return {
        "run_id": row.run_id, "role": row.role, "model": row.model, "mode": row.mode,
        "status": row.status, "runtime": row.runtime, "quantization": row.quantization,
        "benchmark_version": row.benchmark_version, "task_set_hash": row.task_set_hash,
        "config": json.loads(row.config_json or "{}"),
        "scores": json.loads(row.scores_json or "{}"),
        "hardware": json.loads(row.hardware_json or "{}"),
        "error": row.error, "started_at": row.started_at, "finished_at": row.finished_at,
    }


def _task_result_to_dict(row: BenchmarkTaskResultRow) -> dict[str, Any]:
    return {
        "task_id": row.task_id, "step": row.step, "difficulty": row.difficulty,
        "category": row.category, "outcome": row.outcome, "score": row.score,
        "passed": row.passed, "input": json.loads(row.input_json or "null"),
        "output": row.output_text, "expected": json.loads(row.expected_json or "null"),
        "detail": json.loads(row.detail_json or "{}"),
        "timings": json.loads(row.timings_json or "{}"),
        "error": row.error, "started_at": row.started_at, "finished_at": row.finished_at,
    }
