"""Model Evidence — a canonical, derived view over Benchmark Suite runs.

Not a second store: a projection of ``BenchmarkRunRow`` (+ its
``BenchmarkTaskResultRow`` children, for the per-task telemetry no run-level
summary carries) into the shape Model Intelligence, the Router, and the
Mission Planner actually need to decide whether a (model, role) is fit to
serve. One canonical reading of "what did the benchmark measure" — nothing
downstream re-derives its own opinion of the same run, and nothing here
duplicates ``benchmark_suite_run``/``benchmark_suite_task_result`` into a
third table.

``QualificationStatus`` here only ever reaches ``MEASURED`` — an Evidence
object exists because a completed run was found, which is a fact, not a
verdict. Whether that run is good enough for a role (``QUALIFIED``) or rules
a model out (``DISQUALIFIED``) needs configurable, role-specific thresholds
and often a comparison against an incumbent — that decision lives in
``qualification.py``, which reads an ``Evidence`` object but never mutates
it. ``NOT_MEASURED`` is what a caller reports when ``evidence_for`` returns
``None`` — absence of evidence is not this module's to represent as a
sentinel value, per CLAUDE.md's "NOT_MEASURED != 0".
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from backend.benchmark_suite.store import BenchmarkStore


class QualificationStatus(str, Enum):
    UNKNOWN = "unknown"
    NOT_MEASURED = "not_measured"
    MEASURED = "measured"
    QUALIFIED = "qualified"
    DISQUALIFIED = "disqualified"


@dataclass(frozen=True)
class ModelEvidence:
    """One (model, role) run, read back in the shape a consumer needs —
    every field either copied straight off ``RunSummary``/``BenchmarkRunRow``
    or reduced from the run's own task telemetry. Never fabricated: a metric
    the run didn't produce is ``None``, not a guessed number."""

    model: str
    role: str
    run_id: str
    benchmark_version: str
    task_set_hash: str
    timestamp: float

    global_pct: float
    quality_pct: float
    reliability_pct: float
    operational_pct: float
    frontier_sustained: Optional[int]
    frontier_peak: Optional[int]

    easy_pct: float
    medium_pct: float
    hard_pct: float
    expert_pct: float

    total_tasks: int
    timeouts: int
    oom: int
    invalid_outputs: int
    runtime_failures: int
    validator_failures: int

    #: Reduced from every task's ``TelemetrySample`` in this run — mean where
    #: a mean is meaningful, peak where the question is "how much did this
    #: run ever need". ``None`` when the run has no task with that field
    #: measured (e.g. a cloud path that never reports ``vram_peak_mb``).
    ttft_s: Optional[float]
    duration_s: Optional[float]
    prompt_tokens: Optional[int]
    output_tokens: Optional[int]
    prompt_tps: Optional[float]
    generation_tps: Optional[float]
    vram_peak_mb: Optional[int]
    ram_peak_mb: Optional[int]
    gpu_util_pct: Optional[float]

    runtime: str
    runtime_config: dict[str, Any]

    #: Always MEASURED here — see module docstring. Kept as a field (rather
    #: than omitted) because every consumer of "Model Evidence" listed in
    #: the architecture spec reads this name; qualification.py's verdict is
    #: the field that actually varies.
    qualification_status: QualificationStatus = QualificationStatus.MEASURED

    #: §9.3 Lot A — énergie de la puce GPU (energie.py), MBU (efficacite.py),
    #: débit en régime (regime.py). Moyennes sur les tâches qui les ont
    #: mesurés ; `None` pour un run antérieur ou sans capteur, jamais zéro.
    joules_per_output_token: Optional[float] = None
    power_avg_w: Optional[float] = None
    mbu: Optional[float] = None
    #: La sonde de régime du run (même appel répété jusqu'à CV ≤ 5 %).
    #: `generation_tps` ci-dessus reste la moyenne des tâches, et c'est elle
    #: que le routeur retient : un débit de régime sur texte prévisible est
    #: un plafond pour un modèle MTP, pas ce qu'il tiendra en mission.
    regime_tps: Optional[float] = None
    regime_cv: Optional[float] = None
    regime_stable: Optional[bool] = None
    regime_joules_per_output_token: Optional[float] = None
    regime_mbu: Optional[float] = None
    repli_suspect: Optional[bool] = None


def _mean(values: list[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _max(values: list[float]) -> Optional[float]:
    return max(values) if values else None


def _sum(values: list[float]) -> Optional[int]:
    return int(sum(values)) if values else None


def _reduce_telemetry(tasks: list[dict[str, Any]]) -> dict[str, Optional[float]]:
    ttft = [t["timings"]["ttft_s"] for t in tasks if t["timings"].get("ttft_s") is not None]
    duration = [t["timings"]["duration_s"] for t in tasks if t["timings"].get("duration_s")]
    prompt_tok = [t["timings"]["input_tokens"] for t in tasks if t["timings"].get("input_tokens") is not None]
    output_tok = [t["timings"]["output_tokens"] for t in tasks if t["timings"].get("output_tokens") is not None]
    prompt_tps = [t["timings"]["prompt_tokens_per_s"] for t in tasks if t["timings"].get("prompt_tokens_per_s")]
    gen_tps = [t["timings"]["generation_tokens_per_s"] for t in tasks if t["timings"].get("generation_tokens_per_s")]
    vram = [t["timings"]["vram_peak_mb"] for t in tasks if t["timings"].get("vram_peak_mb") is not None]
    ram = [t["timings"]["ram_peak_mb"] for t in tasks if t["timings"].get("ram_peak_mb") is not None]
    gpu = [t["timings"]["gpu_util_pct"] for t in tasks if t["timings"].get("gpu_util_pct") is not None]
    jpt = [t["timings"]["joules_per_output_token"] for t in tasks if t["timings"].get("joules_per_output_token")]
    watts = [t["timings"]["power_avg_w"] for t in tasks if t["timings"].get("power_avg_w")]
    mbus = [t["timings"]["mbu"] for t in tasks if t["timings"].get("mbu")]
    return {
        "ttft_s": _mean(ttft),
        "duration_s": _mean(duration),
        "prompt_tokens": _sum(prompt_tok),
        "output_tokens": _sum(output_tok),
        "prompt_tps": _mean(prompt_tps),
        "generation_tps": _mean(gen_tps),
        "vram_peak_mb": int(_max(vram)) if vram else None,
        "ram_peak_mb": int(_max(ram)) if ram else None,
        "gpu_util_pct": _mean(gpu),
        "joules_per_output_token": _mean(jpt),
        "power_avg_w": _mean(watts),
        "mbu": _mean(mbus),
    }


def _regime(run: dict[str, Any]) -> dict[str, Any]:
    e = (run.get("hardware") or {}).get("efficacite") or {}
    return {
        "regime_tps": e.get("generation_tps"),
        "regime_cv": e.get("cv"),
        "regime_stable": e.get("stable"),
        "regime_joules_per_output_token": e.get("joules_per_output_token"),
        "regime_mbu": e.get("mbu"),
        "repli_suspect": e.get("repli_suspect"),
    }


def _from_run(store: BenchmarkStore, run: dict[str, Any]) -> ModelEvidence:
    scores = run["scores"]
    tasks = store.get_task_results(run["run_id"])
    telemetry = _reduce_telemetry(tasks)
    return ModelEvidence(
        model=run["model"], role=run["role"], run_id=run["run_id"],
        benchmark_version=run["benchmark_version"], task_set_hash=run["task_set_hash"],
        timestamp=run["started_at"],
        global_pct=scores.get("global_pct", 0.0),
        quality_pct=scores.get("quality_pct", 0.0),
        reliability_pct=scores.get("reliability_pct", 0.0),
        operational_pct=scores.get("operational_pct", 0.0),
        frontier_sustained=scores.get("sustained_frontier"),
        frontier_peak=scores.get("peak_frontier"),
        easy_pct=scores.get("easy_pct", 0.0), medium_pct=scores.get("medium_pct", 0.0),
        hard_pct=scores.get("hard_pct", 0.0), expert_pct=scores.get("expert_pct", 0.0),
        total_tasks=scores.get("total_tasks", 0),
        timeouts=scores.get("timeouts", 0), oom=scores.get("oom", 0),
        invalid_outputs=scores.get("invalid_outputs", 0),
        runtime_failures=scores.get("runtime_failures", 0),
        validator_failures=scores.get("validator_errors", 0),
        runtime=run.get("runtime", ""), runtime_config=run.get("config", {}),
        **telemetry, **_regime(run),
    )


def evidence_for(store: BenchmarkStore, *, model: str, role: str) -> Optional[ModelEvidence]:
    """The most recent **completed** run for this (model, role) pair, or
    ``None`` — absence means NOT_MEASURED to every caller, never MEASURED
    with zeroed-out fields. A ``running``/``cancelled``/``failed``/
    ``interrupted`` run carries no trustworthy summary and is skipped rather
    than surfaced as evidence."""
    for run in store.history(role=role, model=model, limit=10):
        if run.get("status") == "completed" and run.get("scores"):
            return _from_run(store, run)
    return None


def latest_evidence(store: BenchmarkStore, *, role: Optional[str] = None,
                     limit: int = 100) -> list[ModelEvidence]:
    """One Evidence per (model, role) pair — the most recent completed run
    of each — for a role, or across every role when ``role`` is omitted.
    Used by qualification/routing sweeps that need "what do we currently
    know", not a single pair's history."""
    seen: set[tuple[str, str]] = set()
    result: list[ModelEvidence] = []
    for run in store.history(role=role, limit=limit):
        if run.get("status") != "completed" or not run.get("scores"):
            continue
        key = (run["model"], run["role"])
        if key in seen:
            continue
        seen.add(key)
        result.append(_from_run(store, run))
    return result
