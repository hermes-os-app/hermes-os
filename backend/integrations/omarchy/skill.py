"""Expose the installed Omarchy skill to Hermes OS skill selection.

The skill body remains owned by Omarchy. Hermes OS only registers a lightweight
metadata descriptor pointing at the installed ``SKILL.md`` so missions can
select it without copying or maintaining a second version.
"""

from __future__ import annotations

from backend.integrations.omarchy.environment import OmarchyEnvironment
from backend.skills.orchestrator import AdaptiveSkillOrchestrator, SkillDescriptor


OMARCHY_SKILL_ID = "omarchy"


def build_omarchy_skill_descriptor(
    environment: OmarchyEnvironment,
) -> SkillDescriptor | None:
    """Build the Hermes OS descriptor for the preferred installed Omarchy skill.

    The global skill is preferred; a profile-local skill is used when no global
    copy is present. The skill content itself is never copied into Hermes OS.
    """
    skill_file = environment.selected_skill_file
    if skill_file is None:
        return None

    try:
        estimated_tokens = max(1, skill_file.stat().st_size // 4)
    except OSError:
        estimated_tokens = 0

    return SkillDescriptor(
        id=OMARCHY_SKILL_ID,
        name="Omarchy",
        description=(
            "End-user Omarchy Linux configuration and system-management guidance "
            "for Hyprland, themes, terminals, shell, plugins, hooks, and the "
            "Omarchy CLI."
        ),
        capabilities=frozenset({
            "linux",
            "omarchy",
            "desktop_configuration",
            "system_configuration",
        }),
        tags=frozenset({
            "omarchy",
            "linux",
            "arch",
            "hyprland",
            "desktop",
            "themes",
            "terminal",
            "system",
        }),
        priority=8,
        estimated_tokens=estimated_tokens,
        metadata={
            "source": "omarchy",
            "external": True,
            "skill_source": environment.selected_skill_source,
            "skill_dir": str(skill_file.parent),
            "skill_file": str(skill_file),
            "global_skill_file": str(environment.skill_file),
            "profile_skill_dirs": [str(path) for path in environment.profile_skill_dirs],
            "omarchy_path": str(environment.omarchy_path)
            if environment.omarchy_path is not None
            else None,
            "cli_path": str(environment.cli_path)
            if environment.cli_path is not None
            else None,
            "config_roots": [str(path) for path in environment.config_roots],
            "protected_roots": [str(path) for path in environment.protected_roots],
        },
    )


def register_omarchy_skill(
    orchestrator: AdaptiveSkillOrchestrator,
    environment: OmarchyEnvironment,
) -> bool:
    """Register the preferred installed Omarchy skill when available."""
    descriptor = build_omarchy_skill_descriptor(environment)
    if descriptor is None:
        return False
    orchestrator._repository.register(descriptor)
    return True
