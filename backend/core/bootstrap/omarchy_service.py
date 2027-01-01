"""Bootstrap factory for the native Omarchy integration."""

from __future__ import annotations

from typing import Any


def make_omarchy(c: Any) -> Any:
    """Build and bind the single Omarchy integration owned by Hermes."""
    from backend.core.agent_registry import get_agent_registry
    from backend.integrations.omarchy.integration import (
        bind_runtime_service,
        build_omarchy_integration,
    )
    from backend.skills.orchestrator import AdaptiveSkillOrchestrator

    aegis = get_agent_registry().get("aegis")
    skill_orchestrator = AdaptiveSkillOrchestrator()
    service = build_omarchy_integration(skill_orchestrator, aegis)
    bind_runtime_service(service)
    return service
