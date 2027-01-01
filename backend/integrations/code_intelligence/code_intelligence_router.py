"""Code Intelligence Router (HOS-055D).

Intelligent routing layer that automatically selects Oh My Pi or
Hermes-native execution based on task characteristics, historical
success, and resource constraints.

Scoring factors:
- Task type fit (primary heuristic)
- LSP / DAP / AST requirements
- Language proficiency
- Historical success rate
- Estimated cost (complexity × tokens)
- Resource availability
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from .code_intelligence_models import (
    CodeIntelligenceTask,
    CodeIntelligenceTaskType,
    CodeProvider,
    ProviderScore,
    RouteReason,
    RoutingDecision,
    SelectionStrategy,
)

# ── Scoring weights ──────────────────────────────────────────

FACTOR_WEIGHTS = {
    "task_fit": 0.30,
    "lsp_dap_ast": 0.20,
    "historical_success": 0.25,
    "cost_efficiency": 0.15,
    "language_match": 0.10,
}

# Task types real one-shot LLM generation can plausibly handle, mapped to a
# genuine config/models.yaml routing task_type (backend/core/router.py).
# DEBUGGING/DIAGNOSTICS/ARCHITECTURE_REVIEW are deliberately absent: they
# need a real debugger session, project-wide static analysis, or diagnostics
# tool a chat completion cannot provide — offering Hermes-native for those
# would be exactly the fabricated capability R-006 exists to remove.
HERMES_NATIVE_TASK_TYPES: dict[CodeIntelligenceTaskType, str] = {
    CodeIntelligenceTaskType.CODE_ANALYSIS: "code_analysis",
    CodeIntelligenceTaskType.CODE_GENERATION: "code_generation",
    CodeIntelligenceTaskType.REFACTORING: "code_refactor",
    CodeIntelligenceTaskType.CODE_REVIEW: "code_analysis",
    CodeIntelligenceTaskType.DOCUMENTATION: "code_analysis",
    CodeIntelligenceTaskType.TEST_GENERATION: "code_generation",
    CodeIntelligenceTaskType.OPTIMIZATION: "code_refactor",
}


class CodeIntelligenceRouter:
    """Routes code tasks to Oh My Pi or Hermes-native execution.

    Thread-safe. Maintains execution history for adaptive scoring.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ohmypi_success: deque[bool] = deque(maxlen=100)
        self._hermes_native_success: deque[bool] = deque(maxlen=100)
        self._execution_history: list[dict[str, Any]] = []

    # ── Public API ──

    def decide(
        self,
        task: CodeIntelligenceTask,
        ohmypi_available: bool = True,
        hermes_native_available: bool = False,
        force_provider: CodeProvider | None = None,
    ) -> RoutingDecision:
        """Determine the best provider for a given code task.

        Args:
            task: The code intelligence task to route.
            ohmypi_available: Whether OhMyPi agent is available.
            hermes_native_available: Whether a real HermesNativeExecutor is
                bound. Defaults False (not True like ohmypi) so a bare
                ``CodeIntelligenceRouter()`` — as every pre-R-006 caller and
                test constructs — keeps its original ohmypi-only behaviour
                unless a caller that actually has an executor opts in.
            force_provider: Override to force a specific provider.

        Returns:
            RoutingDecision with selected provider and scoring details.
        """
        with self._lock:
            # Force override
            if force_provider is not None:
                return RoutingDecision(
                    task_type=task.task_type,
                    selected_provider=force_provider,
                    strategy=SelectionStrategy.SINGLE_BEST,
                    primary_reason=RouteReason.FALLBACK,
                    scores=[ProviderScore(provider=force_provider, score=1.0,
                                         reasoning=[f"Forced to {force_provider.value}"])],
                    metadata={"forced": True},
                )

            # Score every real candidate.
            omp_score = self._score_ohmypi(task) if ohmypi_available else None
            hn_score = self._score_hermes_native(task) if hermes_native_available else None

            candidates: dict[CodeProvider, ProviderScore] = {}
            if omp_score is not None:
                candidates[CodeProvider.OHMYPI] = omp_score
            if hn_score is not None:
                candidates[CodeProvider.HERMES_NATIVE] = hn_score

            if not candidates:
                return RoutingDecision(
                    task_type=task.task_type,
                    selected_provider=CodeProvider.OHMYPI,
                    strategy=SelectionStrategy.SINGLE_BEST,
                    primary_reason=RouteReason.FALLBACK,
                    scores=[],
                    metadata={"error": "No providers available"},
                )

            # Single best among whatever real candidates exist.
            winner, winner_score = max(candidates.items(), key=lambda kv: kv[1].score)
            others = [s for provider, s in candidates.items() if provider != winner]

            primary_reason = RouteReason.HIGHEST_HISTORICAL
            if winner_score.reasoning:
                first = winner_score.reasoning[0]
                for r in RouteReason:
                    if r.value in first:
                        primary_reason = r
                        break

            metadata: dict[str, Any] = {}
            if omp_score is not None:
                metadata["ohmypi_score"] = round(omp_score.score, 4)
            if hn_score is not None:
                metadata["hermes_native_score"] = round(hn_score.score, 4)
            if len(candidates) >= 2:
                all_scores = [s.score for s in candidates.values()]
                metadata["score_diff"] = round(max(all_scores) - min(all_scores), 4)

            return RoutingDecision(
                task_type=task.task_type,
                selected_provider=winner,
                strategy=SelectionStrategy.SINGLE_BEST,
                primary_reason=primary_reason,
                scores=[winner_score, *others],
                metadata=metadata,
            )

    def record_result(
        self, provider: CodeProvider, success: bool, task_type: str = ""
    ) -> None:
        """Record execution result for adaptive historical scoring."""
        with self._lock:
            if provider == CodeProvider.OHMYPI:
                self._ohmypi_success.append(success)
            elif provider == CodeProvider.HERMES_NATIVE:
                self._hermes_native_success.append(success)
            self._execution_history.append({
                "provider": provider.value,
                "success": success,
                "task_type": task_type,
            })
            if len(self._execution_history) > 500:
                self._execution_history = self._execution_history[-500:]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            omp_success = list(self._ohmypi_success)
            hn_success = list(self._hermes_native_success)
            return {
                "ohmypi": {
                    "total": len(omp_success),
                    "success_count": sum(1 for s in omp_success if s),
                    "success_rate": round(sum(1 for s in omp_success if s) / max(len(omp_success), 1) * 100, 1),
                },
                "hermes_native": {
                    "total": len(hn_success),
                    "success_count": sum(1 for s in hn_success if s),
                    "success_rate": round(sum(1 for s in hn_success if s) / max(len(hn_success), 1) * 100, 1),
                },
                "total_executions": len(self._execution_history),
            }

    # ── Private scoring ──

    def _score_ohmypi(self, task: CodeIntelligenceTask) -> ProviderScore:
        """Score Oh My Pi suitability for a task."""
        factors: dict[str, float] = {}
        reasoning: list[str] = []

        # Task fit: OhMyPi excels at LSP/DAP/AST tasks
        omp_strong = {CodeIntelligenceTaskType.REFACTORING,
                      CodeIntelligenceTaskType.DEBUGGING,
                      CodeIntelligenceTaskType.CODE_GENERATION}
        omp_medium = {CodeIntelligenceTaskType.CODE_ANALYSIS,
                      CodeIntelligenceTaskType.OPTIMIZATION,
                      CodeIntelligenceTaskType.CODE_REVIEW}
        omp_weak = {CodeIntelligenceTaskType.ARCHITECTURE_REVIEW,
                    CodeIntelligenceTaskType.DOCUMENTATION}

        if task.task_type in omp_strong:
            task_fit = 0.95
            reasoning.append("OhMyPi strong fit for this task type")
        elif task.task_type in omp_medium:
            task_fit = 0.65
            reasoning.append("OhMyPi medium fit for this task type")
        elif task.task_type in omp_weak:
            task_fit = 0.30
            reasoning.append("OhMyPi weak fit for this task type")
        else:
            task_fit = 0.55
        factors["task_fit"] = task_fit

        # LSP/DAP/AST: OhMyPi's strength
        lsp_count = sum([task.requires_lsp, task.requires_dap, task.requires_ast])
        if lsp_count > 0:
            lsp_score = 1.0
            reasoning.append("OhMyPi provides required LSP/DAP/AST")
        else:
            lsp_score = 0.60  # Still has them, just not needed
        factors["lsp_dap_ast"] = lsp_score

        # Historical success
        with self._lock:
            omp_hist = list(self._ohmypi_success)
            hist_score = sum(1 for s in omp_hist if s) / max(len(omp_hist), 1) if omp_hist else 0.78
        factors["historical_success"] = hist_score

        # Cost: OhMyPi is heavier (Rust binary, LSP/DAP servers)
        cost_score = 0.60
        factors["cost_efficiency"] = cost_score

        # Language match (OhMyPi has broader LSP support)
        lang_score = 0.85
        factors["language_match"] = lang_score

        total = (
            factors["task_fit"] * FACTOR_WEIGHTS["task_fit"] +
            factors["lsp_dap_ast"] * FACTOR_WEIGHTS["lsp_dap_ast"] +
            factors["historical_success"] * FACTOR_WEIGHTS["historical_success"] +
            factors["cost_efficiency"] * FACTOR_WEIGHTS["cost_efficiency"] +
            factors["language_match"] * FACTOR_WEIGHTS["language_match"]
        )

        return ProviderScore(
            provider=CodeProvider.OHMYPI,
            score=round(total, 4),
            factors=factors,
            reasoning=reasoning,
        )

    def _score_hermes_native(self, task: CodeIntelligenceTask) -> ProviderScore | None:
        """Score Hermes's own Model Intelligence -> Runtime -> Ollama path.

        Returns None when the task type has no real mapping in
        HERMES_NATIVE_TASK_TYPES — an ineligible task type is not "scored
        low", it is simply not a candidate, the same way ohmypi_available
        =False removes Oh My Pi rather than giving it a token low score.
        """
        if task.task_type not in HERMES_NATIVE_TASK_TYPES:
            return None

        factors: dict[str, float] = {}
        reasoning: list[str] = []

        hn_strong = {CodeIntelligenceTaskType.CODE_GENERATION,
                     CodeIntelligenceTaskType.DOCUMENTATION,
                     CodeIntelligenceTaskType.TEST_GENERATION}
        hn_medium = {CodeIntelligenceTaskType.CODE_ANALYSIS,
                     CodeIntelligenceTaskType.CODE_REVIEW}
        hn_weak = {CodeIntelligenceTaskType.REFACTORING,
                   CodeIntelligenceTaskType.OPTIMIZATION}

        if task.task_type in hn_strong:
            task_fit = 0.80
            reasoning.append("Hermes-native strong fit for this task type")
        elif task.task_type in hn_medium:
            task_fit = 0.55
            reasoning.append("Hermes-native medium fit for this task type")
        elif task.task_type in hn_weak:
            task_fit = 0.30
            reasoning.append("Hermes-native weak fit for this task type")
        else:
            task_fit = 0.40
        factors["task_fit"] = task_fit

        # LSP/DAP/AST: Hermes-native has none of these — a real requirement
        # for one rules it out almost entirely, same treatment Oh My Pi's
        # absence would get.
        if task.requires_lsp or task.requires_dap or task.requires_ast:
            lsp_score = 0.05
            reasoning.append("Hermes-native lacks LSP/DAP/AST")
        else:
            lsp_score = 0.70
        factors["lsp_dap_ast"] = lsp_score

        with self._lock:
            hn_hist = list(self._hermes_native_success)
            hist_score = sum(1 for s in hn_hist if s) / max(len(hn_hist), 1) if hn_hist else 0.70
        factors["historical_success"] = hist_score

        # Cost: no subprocess/CLI overhead, but a real model load/inference
        # cost applies — mid-high, not free.
        cost_score = 0.75
        factors["cost_efficiency"] = cost_score

        # Language match: Ollama's code models are broadly capable but not
        # tool-integrated the way LSP/AST-backed providers are.
        lang_score = 0.65
        factors["language_match"] = lang_score

        total = (
            factors["task_fit"] * FACTOR_WEIGHTS["task_fit"] +
            factors["lsp_dap_ast"] * FACTOR_WEIGHTS["lsp_dap_ast"] +
            factors["historical_success"] * FACTOR_WEIGHTS["historical_success"] +
            factors["cost_efficiency"] * FACTOR_WEIGHTS["cost_efficiency"] +
            factors["language_match"] * FACTOR_WEIGHTS["language_match"]
        )

        return ProviderScore(
            provider=CodeProvider.HERMES_NATIVE,
            score=round(total, 4),
            factors=factors,
            reasoning=reasoning,
        )

