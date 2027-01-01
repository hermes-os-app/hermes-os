"""Le pont entre l'analyse de performance des modèles et l'Évolution (HOS-065B).

## Ce qui a changé (chantier Intelligence, 2026-10-09)

Cet adaptateur gardait ses propres poids de score, que `update_weights`
modifiait — et que **rien ne lisait** : le routeur classait avec les poids
écrits en dur dans `PerformanceAnalyzer`. Il comparait aussi les modèles
avec `ModelProfile.overall_score`, une seconde formule.

Désormais :

* les poids sont ceux de la politique de score active
  (`scoring_policy.py`) — `get_weights` la lit, il n'y a pas de copie ;
* `propose_weights` (et son alias historique `update_weights`) enregistre
  une **proposition** de politique. Elle ne change rien au routage tant
  qu'elle n'a pas été rejouée, validée et approuvée
  (`evolution/intelligence_evolution.py`) ;
* les comparaisons de modèles passent par le score du profileur — le même
  calcul que le classement et le routeur, historique d'exécution compris.
"""

from __future__ import annotations

import threading
from typing import Any, Optional

from .model_intelligence_models import ModelPerformanceRecord
from .model_profiler import ModelProfiler
from .performance_analyzer import PerformanceAnalyzer
from .scoring_policy import DEFAULT_WEIGHTS, ScoringPolicy, ScoringPolicyStore, politique_active

__all__ = ["DEFAULT_WEIGHTS", "ModelEvolutionAdapter"]


class ModelEvolutionAdapter:
    """Bridges PerformanceAnalyzer with Evolution Engine (HOS-058)."""

    def __init__(
        self,
        profiler: ModelProfiler | None = None,
        analyzer: PerformanceAnalyzer | None = None,
        policy_store: ScoringPolicyStore | None = None,
    ) -> None:
        self._profiler = profiler or ModelProfiler()
        self._analyzer = analyzer or PerformanceAnalyzer()
        self._policy_store = policy_store
        self._lock = threading.RLock()
        self._improvement_suggestions: list[dict[str, Any]] = []

    def _store(self) -> ScoringPolicyStore:
        if self._policy_store is None:
            from .intelligence_store import get_store

            self._policy_store = ScoringPolicyStore(get_store())
        return self._policy_store

    def get_weights(self) -> dict[str, float]:
        """Les poids de la politique **active** — ceux qui classent."""
        return dict(politique_active().weights)

    def propose_weights(self, new_weights: dict[str, float], *, reason: str = "",
                        provenance: str = "evolution",
                        evidence: Optional[dict[str, Any]] = None) -> ScoringPolicy:
        """Proposer des poids. Les facteurs absents gardent leur valeur
        active ; la proposition est validée (bornes) et versionnée, jamais
        appliquée ici."""
        fusion = {**self.get_weights(), **new_weights}
        return self._store().propose(fusion, provenance=provenance,
                                     reason=reason or "proposition de poids",
                                     evidence=evidence)

    def update_weights(self, new_weights: dict[str, float]) -> ScoringPolicy:
        """Alias historique de `propose_weights` : il **propose**. Le nom
        disait « mettre à jour », et c'est précisément ce qui ne doit plus
        arriver sans preuve ni approbation."""
        return self.propose_weights(new_weights, reason="update_weights (appel historique)")

    def analyze_model_performance(self, model_id: str) -> dict[str, Any]:
        """Analyze performance trends for a single model."""
        profile = self._profiler.get_profile(model_id)
        if not profile:
            return {"model_id": model_id, "found": False}

        history = self._profiler.get_performance_history(model_id)
        benchmarks = self._analyzer.get_benchmark_summary(model_id)

        recent = history[-20:] if len(history) > 20 else history
        recent_rate = (sum(1 for r in recent if r.get("success", False)) / len(recent)
                       if recent else None)
        older = history[:-20] if len(history) > 20 else []
        older_rate = (sum(1 for r in older if r.get("success", False)) / len(older)
                      if older else None)

        trend = "insufficient_data"
        if len(history) >= 20 and recent_rate is not None and older_rate is not None:
            trend = "stable"
            if recent_rate > older_rate + 0.1:
                trend = "improving"
            elif older_rate > recent_rate + 0.1:
                trend = "degrading"

        durees = [r.get("duration_ms") for r in recent if r.get("duration_ms")]
        avg_duration = sum(durees) / len(durees) if durees else None
        needs_attention = (recent_rate is not None and recent_rate < 0.7) or trend == "degrading"

        return {
            "model_id": model_id,
            "found": True,
            "total_runs": profile.total_runs,
            "success_rate": profile.success_rate if profile.total_runs else None,
            "recent_success_rate": recent_rate,
            "trend": trend,
            "avg_duration_ms": avg_duration,
            "needs_attention": needs_attention,
            "benchmark_count": benchmarks.get("count", 0),
            "score": round(self._profiler._score(profile), 4),  # noqa: SLF001
        }

    def detect_underperforming_models(self, threshold: float = 0.7) -> list[dict[str, Any]]:
        """Detect models with success rate below threshold."""
        underperforming = []
        for profile in self._profiler.list_profiles():
            if profile.total_runs >= 5 and profile.success_rate < threshold:
                underperforming.append({
                    "model_id": profile.model_id,
                    "name": profile.name,
                    "success_rate": profile.success_rate,
                    "total_runs": profile.total_runs,
                    "suggestion": "Consider replacement or re-benchmarking",
                })
        return underperforming

    def suggest_model_replacement(self, model_id: str) -> dict[str, Any] | None:
        """Des remplaçants mieux notés **par le score qui route**, dans une
        empreinte VRAM comparable."""
        profile = self._profiler.get_profile(model_id)
        if not profile:
            return None
        score_actuel = self._profiler._score(profile)  # noqa: SLF001

        candidates = []
        for other in self._profiler.list_profiles():
            if other.model_id == model_id or not other.chat_capable:
                continue
            if profile.vram_required_mb and other.vram_required_mb > profile.vram_required_mb * 1.3:
                continue  # Too much VRAM
            score = self._profiler._score(other)  # noqa: SLF001
            if score > score_actuel * 1.05:
                breakdown = self._profiler.score_breakdown(other)
                candidates.append({
                    "model_id": other.model_id,
                    "name": other.name,
                    "score": round(score, 4),
                    "coverage": breakdown["coverage"],
                    "vram_mb": other.vram_required_mb,
                    "score_improvement": round((score - score_actuel) * 100, 1),
                })

        candidates.sort(key=lambda x: -x["score_improvement"])
        suggestion = {
            "current_model": {"model_id": profile.model_id, "name": profile.name,
                              "score": round(score_actuel, 4)},
            "candidates": candidates[:3],
            "reason": (f"Success rate {profile.success_rate:.0%} is below threshold"
                       if profile.total_runs else "no execution measured yet"),
            "policy_version": politique_active().version,
        }
        with self._lock:
            self._improvement_suggestions.append(suggestion)
            if len(self._improvement_suggestions) > 200:
                self._improvement_suggestions.pop(0)
        return suggestion

    def get_evolution_summary(self) -> dict[str, Any]:
        all_models = self._profiler.list_profiles()
        underperforming = self.detect_underperforming_models()
        politique = politique_active()
        return {
            "total_models": len(all_models),
            "underperforming_count": len(underperforming),
            "underperforming_models": underperforming,
            "current_weights": dict(politique.weights),
            "policy_version": politique.version,
            "model_trends": [self.analyze_model_performance(p.model_id) for p in all_models[:10]],
        }

    def record_execution(self, record: ModelPerformanceRecord) -> None:
        """Record an execution and update profiler."""
        self._profiler.update_performance(record)
