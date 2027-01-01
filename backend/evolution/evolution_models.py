"""Self-Evolution models for Hermes OS (HOS-058)."""

from __future__ import annotations

from typing import Optional
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class EvolutionType(str, Enum):
    RUNTIME_OPTIMIZATION = "runtime_optimization"
    SKILL_IMPROVEMENT = "skill_improvement"
    MODEL_SWITCH = "model_switch"
    WORKFLOW_OPTIMIZATION = "workflow_optimization"
    AGENT_IMPROVEMENT = "agent_improvement"
    MEMORY_OPTIMIZATION = "memory_optimization"
    ARCHITECTURE_IMPROVEMENT = "architecture_improvement"


class EvolutionStatus(str, Enum):
    """Statuts stricts (chantier Intelligence, 2026-10-09).

    APPROVED ≠ APPLIED : approuvé veut dire « autorisé », pas « fait ».
    APPLIED  ≠ VERIFIED : appliqué veut dire qu'un changement réel a eu lieu
    (un applicateur l'a exécuté) ; vérifié, qu'on l'a **mesuré** ensuite.
    """
    DETECTED = "detected"
    SIMULATED = "simulated"
    APPROVED = "approved"
    APPLIED = "applied"
    VERIFIED = "verified"
    ROLLED_BACK = "rolled_back"
    REJECTED = "rejected"
    FAILED = "failed"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class EvolutionProposal:
    """A proposed evolution improvement."""
    proposal_id: str = ""
    evolution_type: EvolutionType = EvolutionType.RUNTIME_OPTIMIZATION
    target_component: str = ""
    description: str = ""
    #: Gain **attendu**, en pourcentage — une estimation heuristique du
    #: détecteur, jamais une mesure. Le gain réalisé, s'il existe un jour,
    #: vit dans le journal d'évolution (`realized`), à part.
    expected_gain: float = 0.0
    risk_level: RiskLevel = RiskLevel.LOW
    confidence: float = 0.0  # 0-1
    status: EvolutionStatus = EvolutionStatus.DETECTED
    metrics_before: dict[str, float] = field(default_factory=dict)
    metrics_after: dict[str, float] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "proposal_id": self.proposal_id,
            "evolution_type": self.evolution_type.value,
            "target_component": self.target_component,
            "description": self.description,
            "expected_gain": self.expected_gain,
            "expected_gain_basis": "heuristic_estimate",
            "risk_level": self.risk_level.value,
            "confidence": self.confidence,
            "status": self.status.value,
            "metrics_before": self.metrics_before,
            "metrics_after": self.metrics_after,
            "tags": self.tags,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class EvolutionExperiment:
    """Result of simulating a proposed evolution."""
    experiment_id: str = ""
    proposal_id: str = ""
    before_metrics: dict[str, float] = field(default_factory=dict)
    after_metrics: dict[str, float] = field(default_factory=dict)
    result: str = ""  # improvement / no_change / regression
    conclusion: str = ""
    #: `ESTIMATE_ONLY` : une projection déterministe, qui ne prouve rien et
    #: ne suffit jamais à déclarer une amélioration. `REPLAY_ON_JOURNAL` :
    #: un rejeu sur des décisions réellement journalisées.
    basis: str = "ESTIMATE_ONLY"
    simulated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "proposal_id": self.proposal_id,
            "before_metrics": self.before_metrics,
            "after_metrics": self.after_metrics,
            "result": self.result,
            "conclusion": self.conclusion,
            "basis": self.basis,
            "is_evidence": self.basis != "ESTIMATE_ONLY",
            "simulated_at": self.simulated_at.isoformat(),
        }


@dataclass
class OptimizationPattern:
    """A reusable optimization pattern learned from past evolutions."""
    pattern_id: str = ""
    pattern: str = ""
    source: str = ""
    frequency: int = 0
    success_rate: float = 0.0
    avg_gain: float = 0.0
    tags: list[str] = field(default_factory=list)
    discovered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "pattern_id": self.pattern_id,
            "pattern": self.pattern,
            "source": self.source,
            "frequency": self.frequency,
            "success_rate": self.success_rate,
            "avg_gain": self.avg_gain,
            "tags": self.tags,
        }


@dataclass
class EvolutionReport:
    """Periodic evolution report."""
    report_id: str = ""
    period_start: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    period_end: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    improvements_found: int = 0
    applied_changes: list[str] = field(default_factory=list)
    rejected_changes: list[str] = field(default_factory=list)
    #: Measured, realized gain — None when nothing measured it (2026-09-26:
    #: it used to sum the *expected* gains of proposals never really applied).
    total_gain_percent: Optional[float] = None
    proposals: list[str] = field(default_factory=list)
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class SystemMetrics:
    """Instantané de métriques système pour l'analyse d'évolution.

    Chaque champ vaut `None` tant qu'il n'a pas été **mesuré**. Jusqu'au
    2026-10-09 ils valaient 0.0 par défaut, et l'analyseur lisait ce zéro
    comme une mesure : chaque mission terminée — qui ne renseigne que la
    durée et la réussite — produisait « Model score low: 0.00, consider
    model switch » (+30 % attendus), « Skill success rate low: 0.0% » et
    « Memory hit rate low: 0.0% ». Trois propositions sur quatre naissaient
    d'un champ que personne n'avait rempli.
    """
    runtime_avg_latency_ms: Optional[float] = None
    runtime_vram_mb: Optional[float] = None
    runtime_error_rate: Optional[float] = None
    runtime_model_score: Optional[float] = None
    agent_success_rate: Optional[float] = None
    agent_avg_duration_ms: Optional[float] = None
    agent_failure_count: Optional[int] = None
    skill_usage_rate: Optional[float] = None
    skill_success_rate: Optional[float] = None
    skill_unused_ratio: Optional[float] = None
    mission_avg_duration_s: Optional[float] = None
    mission_blocked_count: Optional[int] = None
    mission_repeat_rate: Optional[float] = None
    memory_pattern_count: Optional[int] = None
    memory_hit_rate: Optional[float] = None
    memory_prune_rate: Optional[float] = None
    collected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def mesurees(self) -> dict[str, float]:
        """Les seules métriques renseignées."""
        return {k: v for k, v in self.__dict__.items()
                if k != "collected_at" and v is not None}


EVOLUTION_EVENTS = {
    "proposal_created": "evolution.proposal.created",
    "simulation_completed": "evolution.simulation.completed",
    "simulated": "evolution.simulated",
    "approved": "evolution.approved",
    "rejected": "evolution.rejected",
    "applied": "evolution.applied",
    "verified": "evolution.verified",
    "rolled_back": "evolution.rolled_back",
    "failed": "evolution.failed",
    "pattern_discovered": "evolution.pattern.discovered",
    "report_generated": "evolution.report.generated",
}
