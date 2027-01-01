from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.mission.dependency_resolver import DependencyResolver
from backend.mission.mission_models import Mission, MissionEdge, MissionNode, MissionPriority, MissionStatus
from backend.runtime.cognitive_scheduler import CognitiveScheduler


def test_scheduler_prioritizes_critical_mission_nodes() -> None:
    mission = Mission(
        mission_id="m1",
        priority=MissionPriority.CRITICAL,
        status=MissionStatus.RUNNING,
    )
    first = MissionNode(node_id="slow", title="slow", estimated_duration_ms=40000)
    second = MissionNode(node_id="fast", title="fast", estimated_duration_ms=5000)
    mission.nodes = [first, second]

    selected = CognitiveScheduler().select(mission, [first, second], 2)

    assert [node.node_id for node in selected] == ["fast", "slow"]


def test_scheduler_prefers_node_that_unblocks_more_work() -> None:
    mission = Mission(mission_id="m2", status=MissionStatus.RUNNING)
    root = MissionNode(node_id="root")
    leaf = MissionNode(node_id="leaf")
    independent = MissionNode(node_id="independent")
    mission.nodes = [root, leaf, independent]
    mission.edges = [
        MissionEdge(source_id="root", target_id="leaf"),
    ]

    selected = CognitiveScheduler().select(mission, [independent, root], 2)

    assert [node.node_id for node in selected] == ["root", "independent"]


def test_scheduler_uses_remaining_mission_budget_for_urgency() -> None:
    now = datetime(2026, 9, 16, 7, 0, tzinfo=timezone.utc)
    mission = Mission(
        mission_id="m3",
        status=MissionStatus.RUNNING,
        started_at=now - timedelta(seconds=90),
        max_duration_seconds=100,
    )
    urgent = MissionNode(node_id="urgent", estimated_duration_ms=9000)
    relaxed = MissionNode(node_id="relaxed", estimated_duration_ms=1000)
    mission.nodes = [relaxed, urgent]

    scheduler = CognitiveScheduler()
    selected = scheduler.select(mission, mission.nodes, 2, now=now)

    assert [node.node_id for node in selected] == ["urgent", "relaxed"]


def test_missing_resource_estimate_is_neutral_not_admission() -> None:
    mission = Mission(mission_id="m4")
    unknown = MissionNode(node_id="unknown", estimated_resources={})
    large = MissionNode(
        node_id="large",
        estimated_resources={"vram_gb": 12},
    )
    mission.nodes = [unknown, large]

    scheduler = CognitiveScheduler()
    unknown_score = scheduler.explain(mission, unknown)
    large_score = scheduler.explain(mission, large)

    assert unknown_score.resource_efficiency == 2.0
    assert large_score.resource_efficiency < unknown_score.resource_efficiency


def test_dependency_resolver_consumes_scheduler_for_real_ready_path() -> None:
    mission = Mission(mission_id="m5", priority=MissionPriority.HIGH)
    slow = MissionNode(node_id="slow", estimated_duration_ms=30000)
    fast = MissionNode(node_id="fast", estimated_duration_ms=1000)
    blocked = MissionNode(node_id="blocked", depends_on=["fast"])
    mission.nodes = [slow, blocked, fast]

    resolver = DependencyResolver()
    ready = resolver.get_ready_nodes(mission)

    assert [node.node_id for node in ready] == ["fast", "slow"]
    assert blocked not in ready
