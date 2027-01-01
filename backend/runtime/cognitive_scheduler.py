"""Cognitive scheduling for ready mission nodes.

This module owns one narrow decision: among nodes that the mission dependency
resolver has already established as executable, which nodes should consume the
currently available execution slots first.

It deliberately does not reserve resources, start agents, interrupt work, or
replace ResourceManager/ModelRouter. Admission remains downstream; this layer
only orders and bounds the ready set using information already present on the
mission.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from backend.mission.mission_models import Mission, MissionNode, MissionPriority


@dataclass(frozen=True)
class ScheduleScore:
    """Explainable score used to order one ready node."""

    priority: float
    criticality: float
    urgency: float
    resource_efficiency: float
    duration: float

    @property
    def total(self) -> float:
        return round(
            0.40 * self.priority
            + 0.25 * self.criticality
            + 0.20 * self.urgency
            + 0.10 * self.resource_efficiency
            + 0.05 * self.duration,
            4,
        )


class CognitiveScheduler:
    """Choose which dependency-ready nodes should run first."""

    _PRIORITY = {
        MissionPriority.CRITICAL: 4.0,
        MissionPriority.HIGH: 3.0,
        MissionPriority.NORMAL: 2.0,
        MissionPriority.BACKGROUND: 1.0,
    }

    def select(
        self,
        mission: Mission,
        ready: list[MissionNode],
        slots: int,
        *,
        now: datetime | None = None,
    ) -> list[MissionNode]:
        """Return at most ``slots`` ready nodes in cognitive priority order.

        ``slots`` is the currently available execution capacity obtained by
        the existing ResourceManager-backed gate in GraphExecutor. The
        scheduler never invents capacity and never performs admission itself.
        """
        if slots <= 0 or not ready:
            return []

        effective_now = now or datetime.now(timezone.utc)
        dependents = self._dependent_counts(mission)
        remaining_budget = self._remaining_budget_seconds(mission, effective_now)

        ranked = sorted(
            ready,
            key=lambda node: (
                self._score(
                    node,
                    mission=mission,
                    dependent_count=dependents.get(node.node_id, 0),
                    remaining_budget=remaining_budget,
                ).total,
                node.node_id,
            ),
            reverse=True,
        )
        return ranked[: max(1, int(slots))]

    def explain(
        self,
        mission: Mission,
        node: MissionNode,
        *,
        now: datetime | None = None,
    ) -> ScheduleScore:
        """Return the score breakdown for one node."""
        effective_now = now or datetime.now(timezone.utc)
        return self._score(
            node,
            mission=mission,
            dependent_count=self._dependent_counts(mission).get(node.node_id, 0),
            remaining_budget=self._remaining_budget_seconds(mission, effective_now),
        )

    def _score(
        self,
        node: MissionNode,
        *,
        mission: Mission,
        dependent_count: int,
        remaining_budget: float,
    ) -> ScheduleScore:
        priority = self._PRIORITY.get(mission.priority, 2.0)

        # A node that unlocks many downstream nodes is more valuable now.
        criticality = min(4.0, 1.0 + float(dependent_count))

        duration_s = max(0.0, float(node.estimated_duration_ms)) / 1000.0
        if remaining_budget <= 0:
            urgency = 4.0
        elif duration_s <= 0:
            urgency = 1.0
        else:
            ratio = duration_s / remaining_budget
            urgency = min(4.0, max(0.0, 4.0 * ratio))

        resource_efficiency = self._resource_efficiency(node)
        duration = 4.0 if duration_s <= 0 else min(4.0, 4.0 / max(duration_s, 1.0))

        return ScheduleScore(
            priority=priority,
            criticality=criticality,
            urgency=urgency,
            resource_efficiency=resource_efficiency,
            duration=duration,
        )

    @staticmethod
    def _resource_efficiency(node: MissionNode) -> float:
        """Map an optional estimated VRAM footprint to a bounded score.

        Missing estimates are neutral, not zero: the authoritative resource
        gate later decides admission from measured physical state.
        """
        resources = node.estimated_resources
        if not isinstance(resources, dict):
            return 2.0

        raw = resources.get("vram_bytes")
        if raw is None and resources.get("vram_gb") is not None:
            try:
                raw = float(resources["vram_gb"]) * 1024 * 1024 * 1024
            except (TypeError, ValueError):
                raw = None
        try:
            bytes_required = float(raw)
        except (TypeError, ValueError):
            return 2.0
        if bytes_required <= 0:
            return 2.0
        # Lower estimated footprint gets a higher scheduling score, but only
        # within this heuristic. It never overrides mission priority.
        gb = bytes_required / (1024**3)
        return max(0.0, min(4.0, 4.0 - gb / 4.0))

    @staticmethod
    def _remaining_budget_seconds(mission: Mission, now: datetime) -> float:
        if mission.started_at is None:
            return max(0.0, float(mission.max_duration_seconds))
        elapsed = max(0.0, (now - mission.started_at).total_seconds())
        return max(0.0, float(mission.max_duration_seconds) - elapsed)

    @staticmethod
    def _dependent_counts(mission: Mission) -> dict[str, int]:
        counts = {node.node_id: 0 for node in mission.nodes}
        for edge in mission.edges:
            if edge.source_id in counts:
                counts[edge.source_id] += 1
        return counts
