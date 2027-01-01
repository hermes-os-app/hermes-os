"""Bridge: Benchmark Suite Evidence → Model Intelligence.

``PerformanceAnalyzer.compute_model_score`` already carries a 10%-weight
"benchmark" component (``_compute_benchmark_score``), fed by whatever
``BenchmarkResult`` objects were handed to ``add_benchmark`` — until now,
only ``BenchmarkScheduler``'s single-prompt completion check (HOS-065).
This module is the new, preferred source: it turns a Benchmark Suite
``ModelEvidence`` (a real, graded S1..S8 battery — see
``backend/benchmark_suite/``) into the same ``BenchmarkResult`` shape, so
the one formula that already drives ranking reads real graded evidence
instead of (or alongside) a bare completion signal.

Deliberately **not** a rewrite of ``compute_model_score``: it still reads
``self._benchmarks`` exactly as before, filtered by ``model_id`` only —
confirmed by reading ``_compute_benchmark_score`` — so it does not care
whether a given ``BenchmarkResult`` came from the scheduler or from here,
and feeding it Evidence-derived results never touches the real,
task-type-scoped quality/reliability history (``ModelPerformanceRecord``,
fed by real mission executions) that the other 80% of the score already
depends on. Real execution feedback stays exactly what it was.

The Role↔TaskType mapping below exists only to pick a display-grouping
label for the resulting ``BenchmarkResult.task_type`` field — it is not
read by ``_compute_benchmark_score`` (verified: that function filters by
``model_id`` alone), so an imperfect mapping cannot bias ranking. Nothing
here invents a benchmark_suite ↔ TaskType equivalence that wasn't measured;
it only avoids leaving the field blank.
"""
from __future__ import annotations

from backend.benchmark_suite.evidence import ModelEvidence
from backend.model_intelligence.model_intelligence_models import BenchmarkResult, TaskType
from backend.model_intelligence.performance_analyzer import PerformanceAnalyzer

#: Best current guess for *display grouping only* — see module docstring.
_ROLE_TO_TASK_TYPE: dict[str, TaskType] = {
    "code": TaskType.CODE_GENERATION,
    "orchestrator": TaskType.GENERAL,
    "reasoning": TaskType.REASONING,
    "standard": TaskType.CHAT,
    "vision": TaskType.ANALYSIS,
    "micro": TaskType.CHAT,
    "turbo": TaskType.CHAT,
}


def evidence_to_benchmark_result(evidence: ModelEvidence) -> BenchmarkResult:
    task_type = _ROLE_TO_TASK_TYPE.get(evidence.role, TaskType.GENERAL)
    return BenchmarkResult(
        benchmark_id=evidence.run_id,
        model_id=evidence.model,
        task_type=task_type,
        latency_ms=(evidence.duration_s or 0.0) * 1000.0,
        tokens_per_second=evidence.generation_tps or 0.0,
        vram_usage_mb=evidence.vram_peak_mb or 0,
        ram_usage_mb=evidence.ram_peak_mb or 0,
        # quality_pct is 0..100 (RunSummary's own convention); BenchmarkResult
        # / _compute_benchmark_score expect 0..1, same as every other score
        # in this package.
        quality_score=(evidence.quality_pct or 0.0) / 100.0,
        temperature=float((evidence.runtime_config.get("profile") or {}).get("temperature") or 0.0),
    )


def ingest_evidence(analyzer: PerformanceAnalyzer, evidence: ModelEvidence) -> bool:
    """Record one Evidence run as the analyzer's benchmark signal for this
    model. Idempotent in effect, not in storage: calling this twice for the
    same run just appends twice to ``_benchmarks`` (bounded, same as every
    other repeated ``add_benchmark`` call) — ``get_benchmark_summary``
    already averages over duplicates rather than assuming uniqueness.

    Un run sans ``quality_pct``, ou sans une seule tâche, n'est **pas** versé : il entrait jusqu'ici
    comme une qualité de 0 — un banc non noté devenait un banc raté, et le
    facteur « benchmark » du score descendait sous le neutre d'un modèle
    jamais testé. Rend ``True`` si le run a été versé."""
    if evidence.quality_pct is None or not evidence.total_tasks:
        return False
    analyzer.add_benchmark(evidence_to_benchmark_result(evidence))
    return True
