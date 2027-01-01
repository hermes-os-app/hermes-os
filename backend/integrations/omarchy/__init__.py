"""Omarchy environment integration for Hermes OS.

This package discovers an installed Omarchy environment and the official
Omarchy skill exposed to Hermes Agent. It does not vendor or mutate the
Omarchy skill; Omarchy already installs that skill into Hermes' skill tree.
"""

from backend.integrations.omarchy.capabilities import (
    OMARCHY_CAPABILITIES,
    OmarchyCapability,
    capability_ids,
    capability_manifest,
)
from backend.integrations.omarchy.command_executor import (
    OmarchyCommandExecutor,
    OmarchyCommandResult,
)
from backend.integrations.omarchy.environment import (
    OmarchyEnvironment,
    detect_omarchy,
    omarchy_user_config_roots,
)
from backend.integrations.omarchy.health import (
    OmarchyHealthReport,
    build_omarchy_health_report,
)
from backend.integrations.omarchy.skill import (
    OMARCHY_SKILL_ID,
    build_omarchy_skill_descriptor,
    register_omarchy_skill,
)
from backend.integrations.omarchy.theme import (
    OmarchyThemeOperations,
    OmarchyThemeResult,
)

__all__ = [
    "OMARCHY_CAPABILITIES",
    "OMARCHY_SKILL_ID",
    "OmarchyCapability",
    "OmarchyCommandExecutor",
    "OmarchyCommandResult",
    "OmarchyEnvironment",
    "OmarchyHealthReport",
    "OmarchyThemeOperations",
    "OmarchyThemeResult",
    "build_omarchy_health_report",
    "build_omarchy_skill_descriptor",
    "capability_ids",
    "capability_manifest",
    "detect_omarchy",
    "omarchy_user_config_roots",
    "register_omarchy_skill",
]
