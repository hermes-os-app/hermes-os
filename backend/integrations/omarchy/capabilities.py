"""Declarative capability manifest for the native Omarchy integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CapabilityKind = Literal["read", "mutation"]


@dataclass(frozen=True)
class OmarchyCapability:
    """One supported native Omarchy operation."""

    id: str
    kind: CapabilityKind
    description: str
    argv: tuple[str, ...]
    requires_human_validation: bool = False
    frontend_surface: str = "omarchy-center"


OMARCHY_CAPABILITIES: tuple[OmarchyCapability, ...] = (
    OmarchyCapability("omarchy.health", "read", "Inspect the detected Omarchy installation and runtime readiness.", ()),
    OmarchyCapability("omarchy.capabilities", "read", "Describe the native Omarchy operations exposed by Hermes OS.", ()),
    OmarchyCapability("omarchy.config.inspect", "read", "Inspect metadata for user-controlled Omarchy configuration.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.config.read", "read", "Read one documented user Omarchy configuration file within the governed configuration set.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.config.backups", "read", "Inspect timestamped backups belonging to one documented Omarchy configuration file.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.config.write", "mutation", "Replace a documented user Omarchy configuration file with backup and SHA-256 read-back verification.", (), True, "omarchy-center"),
    OmarchyCapability("omarchy.config.restore", "mutation", "Restore one selected configuration backup through Aegis and verify the restored SHA-256 by read-back.", (), True, "omarchy-center"),
    OmarchyCapability("omarchy.plugins.inspect", "read", "Inspect installed Omarchy shell plugin metadata.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.plugins.install", "mutation", "Install a new Omarchy shell plugin from a git URL, verified by comparing the plugin directory listing before and after.", ("plugin", "add", "<git-url>", "--yes"), True, "omarchy-center"),
    OmarchyCapability("omarchy.plugins.files.list", "read", "List every file inside one installed plugin's directory.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.plugins.files.read", "read", "Read one file inside an installed plugin's directory.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.plugins.files.write", "mutation", "Replace one file inside an already-installed plugin's directory with backup and SHA-256 read-back verification.", (), True, "omarchy-center"),
    OmarchyCapability("omarchy.hooks.list", "read", "List Omarchy lifecycle hook scripts (post-boot.d, theme-set.d, ...).", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.hooks.read", "read", "Read one Omarchy hook script's contents.", (), frontend_surface="omarchy-center"),
    OmarchyCapability("omarchy.hooks.write", "mutation", "Replace one Omarchy hook script inside an existing event category, with backup and SHA-256 read-back verification.", (), True, "omarchy-center"),
    OmarchyCapability("omarchy.shell.ping", "read", "Check the Omarchy Shell IPC endpoint through the trusted shell executable.", ("ping",), False, "omarchy-center"),
    OmarchyCapability("omarchy.shell.rescan_plugins", "mutation", "Ask Omarchy Shell to rescan user plugins.", ("shell", "rescanPlugins"), True, "omarchy-center"),
    OmarchyCapability("omarchy.shell.reload_config", "mutation", "Ask Omarchy Shell to reload user configuration.", ("shell", "reloadConfig"), True, "omarchy-center"),
    OmarchyCapability("omarchy.shell.apply_theme", "mutation", "Ask Omarchy Shell to apply the active theme state.", ("shell", "applyTheme"), True, "omarchy-center"),
    OmarchyCapability("omarchy.theme.list", "read", "List themes installed by Omarchy.", ("theme", "list")),
    OmarchyCapability("omarchy.theme.current", "read", "Read the currently active Omarchy theme.", ("theme", "current")),
    OmarchyCapability("omarchy.theme.colors", "read", "Read the resolved color palette of the currently active Omarchy theme.", (), frontend_surface="theme-bridge"),
    OmarchyCapability("omarchy.theme.set", "mutation", "Change the active Omarchy theme and verify it with an explicit read-back.", ("theme", "set", "<name>"), True),
)


def capability_manifest() -> tuple[dict[str, object], ...]:
    """Return the manifest as JSON-safe dictionaries."""
    return tuple({
        "id": capability.id, "kind": capability.kind, "description": capability.description,
        "argv": list(capability.argv), "requires_human_validation": capability.requires_human_validation,
        "frontend_surface": capability.frontend_surface,
    } for capability in OMARCHY_CAPABILITIES)


def capability_ids() -> tuple[str, ...]:
    """Return stable capability identifiers in declaration order."""
    return tuple(capability.id for capability in OMARCHY_CAPABILITIES)
