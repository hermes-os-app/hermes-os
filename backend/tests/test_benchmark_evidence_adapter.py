"""Bridge: a Benchmark Suite Evidence run becomes the same BenchmarkResult
shape PerformanceAnalyzer.compute_model_score's 10%-weight benchmark
component already reads — feeding real graded evidence into the one
formula that drives ranking, without changing that formula.
"""
from __future__ import annotations

from backend.benchmark_suite.evidence import ModelEvidence
from backend.model_intelligence.benchmark_evidence_adapter import (
    evidence_to_benchmark_result, ingest_evidence,
)
from backend.model_intelligence.model_intelligence_models import ModelProfile
from backend.model_intelligence.performance_analyzer import PerformanceAnalyzer


def _evidence(**overrides) -> ModelEvidence:
    base = dict(
        model="gpt-oss-20b-128k", role="code", run_id="r1",
        benchmark_version="1.1.0", task_set_hash="hash1", timestamp=1.0,
        global_pct=90.6, quality_pct=90.6, reliability_pct=100.0, operational_pct=90.6,
        frontier_sustained=8, frontier_peak=8,
        easy_pct=100.0, medium_pct=100.0, hard_pct=90.0, expert_pct=72.0,
        total_tasks=32, timeouts=0, oom=0, invalid_outputs=0, runtime_failures=0,
        validator_failures=0,
        ttft_s=0.3, duration_s=2.0, prompt_tokens=200, output_tokens=100,
        prompt_tps=300.0, generation_tps=25.0, vram_peak_mb=13500, ram_peak_mb=0,
        gpu_util_pct=88.0, runtime="llamacpp", runtime_config={},
    )
    base.update(overrides)
    return ModelEvidence(**base)


def test_evidence_to_benchmark_result_uses_real_measured_numbers():
    ev = _evidence()

    result = evidence_to_benchmark_result(ev)

    assert result.model_id == "gpt-oss-20b-128k"
    assert result.latency_ms == 2000.0
    assert result.tokens_per_second == 25.0
    assert result.vram_usage_mb == 13500
    assert result.quality_score == 90.6 / 100.0  # 0..1, not 0..100


def test_ingest_evidence_feeds_the_real_ranking_formula():
    analyzer = PerformanceAnalyzer()
    profile = ModelProfile(model_id="gpt-oss-20b-128k", name="gpt-oss-20b-128k")

    before = analyzer.compute_model_score(profile, [])
    ingest_evidence(analyzer, _evidence(quality_pct=100.0))
    after = analyzer.compute_model_score(profile, [])

    assert after > before  # the benchmark component moved, nothing else changed


def test_ingest_evidence_does_not_leak_into_a_different_models_score():
    analyzer = PerformanceAnalyzer()
    other = ModelProfile(model_id="unrelated-model", name="unrelated-model")

    baseline = analyzer.compute_model_score(other, [])
    ingest_evidence(analyzer, _evidence(model="gpt-oss-20b-128k", quality_pct=100.0))
    after = analyzer.compute_model_score(other, [])

    assert after == baseline
