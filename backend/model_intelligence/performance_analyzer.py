"""Performance Analyzer for Hermes OS (HOS-065).

La seule autorité de score général d'un modèle. Ses poids viennent de la
politique de score active (`scoring_policy.py`) ; le routeur, le classement
du Cockpit, `ModelProfile.overall_score` et l'Évolution passent tous par
`score_breakdown` — il n'existe pas d'autre formule dans le dépôt.

Chaque facteur rend sa valeur **et** sa provenance (mesuré / non mesuré).
Un facteur non mesuré vaut le neutre de la politique (0,5) : le chiffre
reste comparable, et la décomposition dit honnêtement qu'il n'est pas une
mesure. Avant, un modèle jamais chronométré prenait 0 en vitesse — plus
bas qu'un modèle mesuré lent — et perdait des routages contre des modèles
plus petits pour cette seule raison (HOS-144, 2026-10-07).
"""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from .model_intelligence_models import (
    BenchmarkResult,
    ModelPerformanceRecord,
    ModelProfile,
)
from .scoring_policy import NEUTRE, ScoringPolicy, politique_active


class PerformanceAnalyzer:
    """Analyzes model performance data and computes dynamic scores."""

    def __init__(self, policy_provider: Optional[Callable[[], ScoringPolicy]] = None) -> None:
        """``policy_provider``: d'où lire la politique active. ``None`` (le
        défaut) lit le fournisseur du processus (`politique_active`), que le
        démarrage branche sur le magasin persistant ; un analyseur de test
        reste donc sur les poids intégrés."""
        self._lock = threading.RLock()
        self._benchmarks: list[BenchmarkResult] = []
        self._max_history = 1000
        self._policy_provider = policy_provider or politique_active

    @property
    def policy(self) -> ScoringPolicy:
        return self._policy_provider()

    def add_benchmark(self, result: BenchmarkResult) -> None:
        with self._lock:
            self._benchmarks.append(result)
            if len(self._benchmarks) > self._max_history:
                self._benchmarks = self._benchmarks[-self._max_history:]

    def score_breakdown(self, profile: ModelProfile,
                        records: list[ModelPerformanceRecord],
                        policy: Optional[ScoringPolicy] = None) -> dict[str, Any]:
        """Le score et sa décomposition, facteur par facteur.

        ``policy`` permet de rejouer une politique **proposée** sans
        l'activer (preuve d'une proposition d'Évolution). Sans elle, la
        politique active.
        """
        policy = policy or self.policy
        facteurs = {
            "quality": self._quality(profile, records),
            "speed": self._speed(profile),
            "reliability": self._reliability(records),
            "resource_efficiency": self._efficiency(profile),
            "benchmark": self._benchmark(profile.model_id),
        }
        total = 0.0
        detail = {}
        for nom, (valeur, mesure) in facteurs.items():
            poids = float(policy.weights.get(nom, 0.0))
            effective = valeur if mesure else NEUTRE
            total += effective * poids
            detail[nom] = {"value": round(valeur, 4) if mesure else None,
                           "effective": round(effective, 4),
                           "weight": poids,
                           "measured": mesure}
        mesures = sum(1 for d in detail.values() if d["measured"])
        return {"score": total, "factors": detail,
                "coverage": round(mesures / len(detail), 3),
                "policy_version": policy.version}

    def compute_model_score(self, profile: ModelProfile,
                            records: list[ModelPerformanceRecord]) -> float:
        """Compute dynamic ModelScore from all available data."""
        return self.score_breakdown(profile, records)["score"]

    def compute_quality_score(self, profile: ModelProfile,
                               records: list[ModelPerformanceRecord]) -> float:
        """Public wrapper for quality score computation."""
        valeur, mesure = self._quality(profile, records)
        return valeur if mesure else NEUTRE

    def get_benchmark_summary(self, model_id: str | None = None) -> dict[str, Any]:
        """Moyennes des bancs. ``count == 0`` rend des ``None`` : aucune
        latence n'a été mesurée, ce qui n'est pas une latence nulle."""
        with self._lock:
            benchmarks = self._benchmarks
            if model_id:
                benchmarks = [b for b in benchmarks if b.model_id == model_id]

            if not benchmarks:
                return {"count": 0, "avg_latency_ms": None, "avg_tps": None,
                        "avg_quality": None, "avg_vram_mb": None}

            return {
                "count": len(benchmarks),
                "avg_latency_ms": round(sum(b.latency_ms for b in benchmarks) / len(benchmarks), 1),
                "avg_tps": round(sum(b.tokens_per_second for b in benchmarks) / len(benchmarks), 1),
                "avg_quality": round(sum(b.quality_score for b in benchmarks) / len(benchmarks), 3),
                "avg_vram_mb": round(sum(b.vram_usage_mb for b in benchmarks) / len(benchmarks), 0),
            }

    # ── facteurs : (valeur 0..1, mesuré ?) ─────────────────────────

    def _quality(self, profile: ModelProfile,
                 records: list[ModelPerformanceRecord]) -> tuple[float, bool]:
        score, mesure = NEUTRE, False
        if profile.task_scores:
            score = sum(profile.task_scores.values()) / len(profile.task_scores)
            mesure = True
        rated = [r.human_rating for r in records if r.human_rating > 0]
        if rated:
            avis = sum(rated) / len(rated)
            score = (score * 0.6 + avis * 0.4) if mesure else avis
            mesure = True
        return min(1.0, max(0.0, score)), mesure

    def _speed(self, profile: ModelProfile) -> tuple[float, bool]:
        tps = profile.tokens_per_second
        if tps <= 0:
            return NEUTRE, False
        if tps >= 80:
            return 1.0, True
        if tps >= 40:
            return 0.8, True
        if tps >= 20:
            return 0.6, True
        if tps >= 10:
            return 0.4, True
        return 0.2, True

    def _reliability(self, records: list[ModelPerformanceRecord]) -> tuple[float, bool]:
        if not records:
            return NEUTRE, False
        successes = sum(1 for r in records if r.success)
        return successes / len(records), True

    def _efficiency(self, profile: ModelProfile) -> tuple[float, bool]:
        if profile.vram_required_mb <= 0:
            return NEUTRE, False
        # Lower VRAM = higher efficiency (80GB = 0, 2GB = 1)
        return max(0.0, 1.0 - (profile.vram_required_mb / 80000.0)), True

    def _benchmark(self, model_id: str) -> tuple[float, bool]:
        with self._lock:
            relevant = [b for b in self._benchmarks if b.model_id == model_id]
        if not relevant:
            return NEUTRE, False
        avg_quality = sum(b.quality_score for b in relevant) / len(relevant)
        return min(1.0, avg_quality * 1.2), True  # Slight boost for benchmarked models

    # Accesseurs historiques, gardés pour les appelants existants : ils
    # rendent la valeur **effective** (neutre si non mesuré).
    def _compute_speed_score(self, profile: ModelProfile) -> float:
        valeur, _ = self._speed(profile)
        return valeur

    def _compute_efficiency_score(self, profile: ModelProfile) -> float:
        valeur, _ = self._efficiency(profile)
        return valeur

    def _compute_reliability_score(self, records: list[ModelPerformanceRecord]) -> float:
        valeur, _ = self._reliability(records)
        return valeur
