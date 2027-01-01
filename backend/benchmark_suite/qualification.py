"""Is a (model, role) Evidence good enough to serve, and how does it compare
to the incumbent already serving that role?

Deliberately not ``candidate.global_pct > incumbent.global_pct``: a single
number hides *why* one run beat another, and a candidate that wins on
``global_pct`` by answering fast and shallow while timing out twice as often
is not a better incumbent. Every verdict here is gate-by-gate — capability
(frontier), quality, reliability, operational failures, and (optionally)
measured resource footprint — each configurable, each visible in the
verdict's own ``gates`` tuple, so a caller can see exactly which axis
failed rather than trust one aggregate.

No leaderboard: ``compare_candidate`` never ranks more than two runs against
each other, and only ever calls a winner when the comparison is unambiguous
(one qualified, one not). Two qualified runs are reported with their deltas,
not a verdict — that choice stays with whoever reads the comparison.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from backend.benchmark_suite.evidence import ModelEvidence, QualificationStatus


@dataclass(frozen=True)
class QualificationGates:
    """Thresholds a role can tune — the mission's own defaults are
    deliberately conservative (matching the CODE reference run's own
    reliability=100, 0 timeouts) rather than tight, since a gate that's too
    strict just reclassifies MEASURED-but-fine runs as DISQUALIFIED without
    anyone deciding that was wanted.

    ``max_vram_mb`` is the one resource gate this module owns, and it is
    **not** a live admission decision — that authority belongs entirely to
    ``ResourceManager`` (see CLAUDE.md, R-3/R-4: "une seule vérité de
    capacité, et personne ne la recalcule"). This gate only pre-filters a
    candidate whose *measured* benchmark footprint could not possibly fit
    this deployment's hardware, using Evidence's own ``vram_peak_mb`` —
    never a second capacity computation, and ``None`` (the default) leaves
    it unchecked entirely.
    """

    min_reliability_pct: float = 90.0
    min_quality_pct: float = 50.0
    min_sustained_frontier: Optional[int] = None
    max_timeouts: Optional[int] = None
    max_runtime_failures: Optional[int] = None
    max_vram_mb: Optional[int] = None


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class QualificationVerdict:
    model: str
    role: str
    status: QualificationStatus
    gates: tuple[GateResult, ...] = field(default_factory=tuple)
    evidence: Optional[ModelEvidence] = None

    @property
    def reasons(self) -> list[str]:
        return [g.detail for g in self.gates if not g.passed]


def _run_gates(evidence: ModelEvidence, gates: QualificationGates) -> tuple[GateResult, ...]:
    results = [
        GateResult(
            "reliability", evidence.reliability_pct >= gates.min_reliability_pct,
            f"reliability_pct={evidence.reliability_pct} < seuil {gates.min_reliability_pct}"
            if evidence.reliability_pct < gates.min_reliability_pct else "ok",
        ),
        GateResult(
            "quality", evidence.quality_pct >= gates.min_quality_pct,
            f"quality_pct={evidence.quality_pct} < seuil {gates.min_quality_pct}"
            if evidence.quality_pct < gates.min_quality_pct else "ok",
        ),
    ]
    if gates.min_sustained_frontier is not None:
        ok = (evidence.frontier_sustained or 0) >= gates.min_sustained_frontier
        results.append(GateResult(
            "frontier", ok,
            "ok" if ok else
            f"frontier_sustained={evidence.frontier_sustained} < seuil {gates.min_sustained_frontier}",
        ))
    if gates.max_timeouts is not None:
        ok = evidence.timeouts <= gates.max_timeouts
        results.append(GateResult(
            "operational_timeouts", ok,
            "ok" if ok else f"timeouts={evidence.timeouts} > seuil {gates.max_timeouts}",
        ))
    if gates.max_runtime_failures is not None:
        ok = evidence.runtime_failures <= gates.max_runtime_failures
        results.append(GateResult(
            "operational_runtime_failures", ok,
            "ok" if ok else
            f"runtime_failures={evidence.runtime_failures} > seuil {gates.max_runtime_failures}",
        ))
    if gates.max_vram_mb is not None:
        # A never-measured footprint does not fail this gate — it isn't
        # evidence the model doesn't fit, only that nothing checked. The
        # resource comparability caveat is the same reasoning as
        # CAUSES_IMPUTABLES_AU_MODELE elsewhere: absence of a signal is not
        # a negative signal.
        ok = evidence.vram_peak_mb is None or evidence.vram_peak_mb <= gates.max_vram_mb
        results.append(GateResult(
            "resource_vram", ok,
            "ok" if ok else f"vram_peak_mb={evidence.vram_peak_mb} > seuil {gates.max_vram_mb}",
        ))
    return tuple(results)


def qualify(
    model: str, role: str, evidence: Optional[ModelEvidence],
    gates: QualificationGates = QualificationGates(),
) -> QualificationVerdict:
    """The one entry point that turns Evidence into a verdict. ``evidence``
    is ``None`` exactly when nothing completed for this (model, role) —
    NOT_MEASURED, never a fabricated DISQUALIFIED."""
    if evidence is None:
        return QualificationVerdict(model=model, role=role, status=QualificationStatus.NOT_MEASURED)
    results = _run_gates(evidence, gates)
    status = (
        QualificationStatus.QUALIFIED if all(g.passed for g in results)
        else QualificationStatus.DISQUALIFIED
    )
    return QualificationVerdict(model=model, role=role, status=status, gates=results, evidence=evidence)


def comparable(a: ModelEvidence, b: ModelEvidence) -> tuple[bool, Optional[str]]:
    """Two runs are directly comparable only when they share role,
    benchmark_version, and task_set_hash — the same battery, scored the
    same way, against the same role. Anything else compares apples to a
    different, unrelated fruit."""
    if a.role != b.role:
        return False, f"rôles différents ({a.role!r} vs {b.role!r})"
    if a.benchmark_version != b.benchmark_version:
        return False, (
            f"versions de benchmark différentes ({a.benchmark_version!r} vs "
            f"{b.benchmark_version!r})"
        )
    if a.task_set_hash != b.task_set_hash:
        return False, "task_set_hash différent — batteries de tâches différentes"
    return True, None


@dataclass(frozen=True)
class ComparisonResult:
    candidate: QualificationVerdict
    incumbent: QualificationVerdict
    comparable: bool
    comparability_reason: Optional[str]
    #: Per-axis candidate-minus-incumbent deltas — only populated when both
    #: sides have evidence, comparable or not (a caller may still want to
    #: see the numbers even across an incompatible pair, as long as the
    #: incompatibility itself is surfaced via ``comparability_reason``).
    deltas: dict[str, float] = field(default_factory=dict)
    #: Set only when the comparison is unambiguous: exactly one side is
    #: QUALIFIED and the other is not. Two QUALIFIED runs, or two
    #: DISQUALIFIED/NOT_MEASURED runs, leave this ``None`` — deliberately no
    #: leaderboard tie-break here (see module docstring).
    recommended: Optional[str] = None


def compare_candidate(
    candidate_model: str, incumbent_model: str, role: str,
    candidate_evidence: Optional[ModelEvidence], incumbent_evidence: Optional[ModelEvidence],
    gates: QualificationGates = QualificationGates(),
) -> ComparisonResult:
    candidate_verdict = qualify(candidate_model, role, candidate_evidence, gates)
    incumbent_verdict = qualify(incumbent_model, role, incumbent_evidence, gates)

    is_comparable, reason = True, None
    if candidate_evidence is not None and incumbent_evidence is not None:
        is_comparable, reason = comparable(candidate_evidence, incumbent_evidence)
    elif candidate_evidence is None or incumbent_evidence is None:
        is_comparable, reason = False, "au moins un des deux côtés n'a pas d'evidence mesurée"

    deltas: dict[str, float] = {}
    if candidate_evidence is not None and incumbent_evidence is not None:
        deltas = {
            "global_pct": round(candidate_evidence.global_pct - incumbent_evidence.global_pct, 1),
            "quality_pct": round(candidate_evidence.quality_pct - incumbent_evidence.quality_pct, 1),
            "reliability_pct": round(
                candidate_evidence.reliability_pct - incumbent_evidence.reliability_pct, 1),
        }

    recommended = None
    if candidate_verdict.status == QualificationStatus.QUALIFIED and \
            incumbent_verdict.status != QualificationStatus.QUALIFIED:
        recommended = candidate_model
    elif incumbent_verdict.status == QualificationStatus.QUALIFIED and \
            candidate_verdict.status != QualificationStatus.QUALIFIED:
        recommended = incumbent_model

    return ComparisonResult(
        candidate=candidate_verdict, incumbent=incumbent_verdict,
        comparable=is_comparable, comparability_reason=reason,
        deltas=deltas, recommended=recommended,
    )
