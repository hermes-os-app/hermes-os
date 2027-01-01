"""Evolution Engine for Hermes OS (HOS-058).

Central orchestrator that manages the full self-evolution pipeline:

Collect Metrics → Analyze → Detect Improvement → Create Proposal
→ Simulate → Validate → Apply → Store Experience
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Any, Callable

from .evolution_analyzer import EvolutionAnalyzer
from .evolution_models import (
    EVOLUTION_EVENTS,
    EvolutionProposal,
    EvolutionReport,
    EvolutionStatus,
    EvolutionType,
    SystemMetrics,
)
from .evolution_simulator import EvolutionSimulator
from .evolution_validator import EvolutionValidator, ValidationVerdict
from .improvement_detector import ImprovementDetector


def _metriques_de_projection(metrics: SystemMetrics) -> dict[str, float]:
    """Les métriques mesurées, aux noms que la projection connaît."""
    m = metrics.mesurees()
    noms = {"runtime_avg_latency_ms": "latency_ms", "agent_success_rate": "success_rate",
            "memory_hit_rate": "hit_rate"}
    return {noms[k]: v for k, v in m.items() if k in noms}


class EvolutionEngine:
    """Central orchestrator for self-evolution.

    Pipeline:
        1. Collect metrics
        2. Analyze (via EvolutionAnalyzer)
        3. Detect improvements (via ImprovementDetector)
        4. Create proposals
        5. Simulate impact (via EvolutionSimulator)
        6. Validate (via EvolutionValidator + Security)
        7. Apply
        8. Store experience
    """

    def __init__(self, on_event: Callable | None = None, *,
                 aegis_gate: Callable[[str], tuple[str, str]] | None = None,
                 ledger: Any = None) -> None:
        """``aegis_gate`` : la porte Aegis réelle (`intelligence_evolution.
        aegis_gate_reel`). Branchée, elle a le dernier mot sur toute
        validation : le validateur de ce module classe le **risque**, il ne
        décide pas de la sécurité. ``ledger`` : un `IntelligenceEvolution`
        qui journalise chaque proposition (persistance, statuts stricts)."""
        self._lock = threading.RLock()
        self._on_event = on_event
        self._aegis_gate = aegis_gate
        self._ledger = ledger

        self.analyzer = EvolutionAnalyzer()
        self.detector = ImprovementDetector()
        self.simulator = EvolutionSimulator()
        self.validator = EvolutionValidator()

        self._proposals: dict[str, EvolutionProposal] = {}
        self._reports: deque[EvolutionReport] = deque(maxlen=50)
        self._applied_count = 0

    def ingest_metrics(self, metrics: SystemMetrics) -> list[EvolutionProposal]:
        """Ingest system metrics and run full analysis pipeline."""
        with self._lock:
            self.analyzer.ingest_metrics(metrics)

            # Analyze
            proposals = self.analyzer.analyze_all(metrics)
            for p in proposals:
                self._proposals[p.proposal_id] = p
                self._journaliser(p)
                self._publish(EVOLUTION_EVENTS["proposal_created"], {
                    "proposal_id": p.proposal_id,
                    "type": p.evolution_type.value,
                    "target": p.target_component,
                    "description": p.description,
                })

            # Detect additional improvements
            self._run_detection(metrics)

            return proposals

    def run_full_pipeline(self, metrics: SystemMetrics) -> list[dict]:
        """Run the complete evolution pipeline.

        Returns results for each processed proposal.
        """
        proposals = self.ingest_metrics(metrics)
        results = []

        for proposal in proposals:
            # Projection ESTIMATE_ONLY sur les seules métriques mesurées —
            # elle illustre la proposition, elle ne la prouve pas.
            experiment = self.simulator.simulate(proposal, _metriques_de_projection(metrics))
            proposal.status = EvolutionStatus.SIMULATED
            self._publish(EVOLUTION_EVENTS["simulation_completed"], {
                "proposal_id": proposal.proposal_id,
                "result": experiment.result,
                "conclusion": experiment.conclusion,
            })

            # Validate — le risque par le validateur, la sécurité par Aegis.
            verdict = self._valider(proposal)

            if verdict == ValidationVerdict.ALLOW:
                self._approve_without_applying(proposal)
                results.append({
                    "proposal_id": proposal.proposal_id,
                    "action": "approved",
                    "verdict": "allow",
                })
            elif verdict == ValidationVerdict.REVIEW:
                proposal.status = EvolutionStatus.DETECTED  # Keep for review
                results.append({
                    "proposal_id": proposal.proposal_id,
                    "action": "flagged_for_review",
                    "verdict": "review",
                })
            else:
                proposal.status = EvolutionStatus.REJECTED
                self._publish(EVOLUTION_EVENTS["failed"], {
                    "proposal_id": proposal.proposal_id,
                    "reason": "Rejected by validator",
                })
                results.append({
                    "proposal_id": proposal.proposal_id,
                    "action": "rejected",
                    "verdict": "deny",
                })

        return results

    def _valider(self, proposal: EvolutionProposal) -> ValidationVerdict:
        verdict = self.validator.validate(proposal)
        if self._aegis_gate is None or verdict == ValidationVerdict.DENY:
            return verdict
        try:
            aegis, _ = self._aegis_gate(f"évolution {proposal.proposal_id} : {proposal.description}")
        except Exception:
            return ValidationVerdict.REVIEW  # une porte en panne ne vaut jamais un « oui »
        if aegis == "deny":
            return ValidationVerdict.DENY
        if aegis != "allow":
            return ValidationVerdict.REVIEW
        return verdict

    def _journaliser(self, proposal: EvolutionProposal) -> None:
        if self._ledger is None:
            return
        try:
            self._ledger.record_detection(proposal, regrouper=True)
        except Exception:
            # Journal indisponible : la détection reste en mémoire, comme avant.
            pass

    def apply(self, proposal_id: str) -> tuple[bool, str]:
        """Aucune proposition de ce moteur n'a d'applicateur : rien n'est
        appliqué, et on le dit. Les changements applicables passent par le
        journal d'évolution (`intelligence_evolution`)."""
        with self._lock:
            if proposal_id not in self._proposals:
                return False, "proposition inconnue"
        return False, ("aucun applicateur pour ce type de proposition — elle peut être "
                       "approuvée, jamais appliquée par ce moteur")

    def approve(self, proposal_id: str) -> bool:
        """Manually approve a proposal for application."""
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                return False
            proposal.status = EvolutionStatus.APPROVED
            self._publish(EVOLUTION_EVENTS["approved"], {
                "proposal_id": proposal_id,
                "type": proposal.evolution_type.value,
            })
            self._approve_without_applying(proposal)
            if self._ledger is not None:
                try:
                    self._ledger.record_detection(proposal)
                    self._ledger.approve(proposal_id, by="operator")
                except Exception:
                    pass
            return True

    def reject(self, proposal_id: str) -> bool:
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                return False
            proposal.status = EvolutionStatus.REJECTED
            return True

    def generate_report(self) -> EvolutionReport:
        """Generate an evolution report for the current period."""
        with self._lock:
            proposals = list(self._proposals.values())
            applied = [p for p in proposals if p.status == EvolutionStatus.APPLIED]
            rejected = [p for p in proposals if p.status == EvolutionStatus.REJECTED]

            report = EvolutionReport(
                report_id=f"report_{int(__import__('time').time())}",
                improvements_found=len(proposals),
                applied_changes=[p.description for p in applied],
                rejected_changes=[p.description for p in rejected],
                # Realized gain: only a measured one counts — none exists
                # while no proposal can really be applied (see
                # _approve_without_applying). None, never an expectation.
                total_gain_percent=None,
                proposals=[p.proposal_id for p in proposals],
            )
            self._reports.append(report)
            self._publish(EVOLUTION_EVENTS["report_generated"], {
                "report_id": report.report_id,
                "improvements_found": report.improvements_found,
                "applied": len(report.applied_changes),
            })
            return report

    def get_reports(self, limit: int = 10) -> list[EvolutionReport]:
        with self._lock:
            return list(self._reports)[-limit:]

    def get_proposals(self, status: EvolutionStatus | None = None) -> list[EvolutionProposal]:
        with self._lock:
            proposals = list(self._proposals.values())
            if status:
                proposals = [p for p in proposals if p.status == status]
            return sorted(proposals, key=lambda p: p.created_at, reverse=True)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            proposals = list(self._proposals.values())
            return {
                "total_proposals": len(proposals),
                "applied_count": self._applied_count,
                # None, not 0.0: no gain has been measured (see
                # _approve_without_applying) — NOT_MEASURED != 0.
                "total_gain_percent": None,
                "by_status": {
                    s.value: sum(1 for p in proposals if p.status == s)
                    for s in EvolutionStatus
                },
                "by_type": {
                    t.value: sum(1 for p in proposals if p.evolution_type == t)
                    for t in EvolutionType
                },
                "analyzer": self.analyzer.stats(),
                "detector": self.detector.stats(),
                "simulator": self.simulator.stats(),
                "validator": self.validator.stats(),
            }

    # ── Private ──

    def _run_detection(self, metrics: SystemMetrics) -> None:
        """Les détecteurs dont **toutes** les entrées sont mesurées — un
        détecteur nourri d'un `None` ne détecte rien, il ne devine pas."""
        m = metrics
        detectors = []
        if m.runtime_avg_latency_ms is not None and m.runtime_error_rate is not None:
            detectors.append(self.detector.detect_runtime_underperformance(
                m.runtime_avg_latency_ms, m.runtime_error_rate))
        if m.skill_unused_ratio is not None:
            detectors.append(self.detector.detect_unnecessary_skills(m.skill_unused_ratio))
        if m.mission_repeat_rate is not None and m.mission_avg_duration_s is not None:
            detectors.append(self.detector.detect_inefficient_workflow(
                m.mission_repeat_rate, m.mission_avg_duration_s * 1000))
        for proposal in detectors:
            if proposal is not None:
                self._proposals[proposal.proposal_id] = proposal
                self._journaliser(proposal)

    def _approve_without_applying(self, proposal: EvolutionProposal) -> None:
        """A validated proposal stays APPROVED — nothing here can apply it.

        Until 2026-09-26 this was `_apply_proposal`: it set APPLIED, added the
        proposal's *expected* gain to the running total and published
        `evolution.applied` — while changing nothing in the system. Reports
        then showed "+20 %" in green and "Appliqué : …" for improvements that
        never happened (found wiring the analysis button in /apercu, when a
        single call came back "applied"). No evolution type has a real
        applier yet; APPLIED and a realized gain are reserved for one that
        does, with a measurement behind the gain."""
        proposal.status = EvolutionStatus.APPROVED
        self._publish(EVOLUTION_EVENTS["approved"], {
            "proposal_id": proposal.proposal_id,
            "expected_gain": proposal.expected_gain,
            "target": proposal.target_component,
            "applied": False,
        })

    def _publish(self, event_type: str, payload: dict, severity: str = "info") -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(event_type, payload, severity=severity)
        except Exception:
            pass
