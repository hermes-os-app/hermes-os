"""High-level Omarchy integration facade."""

from __future__ import annotations

from dataclasses import dataclass

from backend.skills.orchestrator import AdaptiveSkillOrchestrator

from .command_executor import OmarchyCommandExecutor
from .environment import OmarchyEnvironment, detect_omarchy
from .shell import OmarchyShellOperations
from .skill import register_omarchy_skill
from .theme import OmarchyThemeOperations


@dataclass(frozen=True)
class OmarchyIntegration:
    """Resolved Omarchy integration state and typed command capabilities."""

    environment: OmarchyEnvironment
    command_executor: OmarchyCommandExecutor
    theme: OmarchyThemeOperations
    shell: OmarchyShellOperations
    skill_registered: bool

    @property
    def available(self) -> bool:
        return self.environment.cli_available

    @property
    def ready(self) -> bool:
        return self.environment.ready and self.skill_registered

    @property
    def status(self) -> str:
        if self.ready:
            return "ready"
        if self.environment.detected:
            return "degraded"
        return "not_installed"

    @property
    def status_detail(self) -> str:
        if self.ready:
            return "Omarchy CLI and an installed skill are available."
        if not self.environment.detected:
            return "Omarchy was not detected."
        if not self.environment.cli_available and not self.environment.skill_available:
            return "Omarchy was detected, but neither the CLI nor an installed skill is available."
        if not self.environment.cli_available:
            return "Omarchy skill is available, but the Omarchy CLI is unavailable."
        if not self.environment.skill_available:
            return "Omarchy CLI is available, but the Omarchy skill is unavailable."
        if not self.skill_registered:
            return "Omarchy skill was discovered but could not be registered."
        return "Omarchy integration is not ready."

    def statistics(self) -> dict[str, object]:
        return {
            "status": self.status,
            "ready": self.ready,
            "available": self.available,
            "status_detail": self.status_detail,
            "skill_registered": self.skill_registered,
            "cli_available": self.environment.cli_available,
            "shell_available": self.environment.shell_available,
            "skill_available": self.environment.skill_available,
        }


_runtime_service: OmarchyIntegration | None = None


def bind_runtime_service(service: OmarchyIntegration) -> None:
    global _runtime_service
    _runtime_service = service


def get_runtime_service() -> OmarchyIntegration | None:
    return _runtime_service


def build_omarchy_integration(
    orchestrator: AdaptiveSkillOrchestrator,
    aegis: object,
) -> OmarchyIntegration:
    environment = detect_omarchy()
    skill_registered = register_omarchy_skill(orchestrator, environment)
    executor = OmarchyCommandExecutor(environment, aegis)
    shell = OmarchyShellOperations(environment, aegis)
    return OmarchyIntegration(
        environment=environment,
        command_executor=executor,
        theme=OmarchyThemeOperations(executor),
        shell=shell,
        skill_registered=skill_registered,
    )
