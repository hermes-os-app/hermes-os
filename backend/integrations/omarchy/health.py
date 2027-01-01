"""Health reporting for the native Omarchy integration.

The probe is deliberately read-only and side-effect free. It reports what Hermes
OS can prove from the discovered filesystem/runtime metadata without executing
an Omarchy command or altering configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .environment import OmarchyEnvironment


@dataclass(frozen=True)
class OmarchyHealthReport:
    """Machine-readable health state for the Omarchy integration."""

    status: str
    detected: bool
    cli_available: bool
    cli_path: str | None
    skill_available: bool
    skill_file: str | None
    skill_source: str | None
    hermes_home: str
    config_roots: tuple[str, ...]
    protected_roots: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "detected": self.detected,
            "cli_available": self.cli_available,
            "cli_path": self.cli_path,
            "skill_available": self.skill_available,
            "skill_file": self.skill_file,
            "skill_source": self.skill_source,
            "hermes_home": self.hermes_home,
            "config_roots": list(self.config_roots),
            "protected_roots": list(self.protected_roots),
            "detail": self.detail,
        }


def build_omarchy_health_report(
    environment: OmarchyEnvironment,
    *,
    skill_registered: bool | None = None,
) -> OmarchyHealthReport:
    """Build a stable diagnostics report from an already-discovered environment."""
    if not environment.detected:
        status = "not_installed"
        detail = "Omarchy was not detected."
    elif not environment.cli_available:
        status = "degraded"
        detail = "Omarchy was detected, but the Omarchy CLI is unavailable."
    elif not environment.skill_available:
        status = "degraded"
        detail = "Omarchy CLI is available, but the Omarchy skill is unavailable."
    elif skill_registered is False:
        status = "degraded"
        detail = "Omarchy skill is available, but Hermes OS did not register it."
    else:
        status = "ready"
        detail = "Omarchy CLI and an installed Omarchy skill are available."

    return OmarchyHealthReport(
        status=status,
        detected=environment.detected,
        cli_available=environment.cli_available,
        cli_path=str(environment.cli_path) if environment.cli_path is not None else None,
        skill_available=environment.skill_available,
        skill_file=(
            str(environment.selected_skill_file)
            if environment.selected_skill_file is not None
            else None
        ),
        skill_source=environment.selected_skill_source,
        hermes_home=str(environment.hermes_home),
        config_roots=tuple(str(path) for path in environment.config_roots),
        protected_roots=tuple(str(path) for path in environment.protected_roots),
        detail=detail,
    )
