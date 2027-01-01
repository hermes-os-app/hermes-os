"""MCP package bootstrap.

The core server keeps its tool list in one place. Native integrations can extend
that list here without duplicating the FastMCP construction itself; this keeps
`create_mcp_server()` authoritative while allowing the integration package to
remain modular.
"""

from .server import _ALL_TOOLS as _ALL_TOOLS_CORE
from backend.integrations.omarchy.mcp import (
    omarchy_capabilities,
    omarchy_config_backups,
    omarchy_config_inventory,
    omarchy_config_read,
    omarchy_config_restore,
    omarchy_health,
    omarchy_plugin_inventory,
    omarchy_shell_operation,
    omarchy_theme_current,
    omarchy_theme_list,
    omarchy_theme_set,
)
from backend.integrations.omarchy.agent import OUTILS_AGENT as _OUTILS_OMARCHY_AGENT

for _tool in (
    omarchy_health,
    omarchy_capabilities,
    omarchy_config_inventory,
    omarchy_config_read,
    omarchy_config_backups,
    omarchy_config_restore,
    omarchy_plugin_inventory,
    omarchy_shell_operation,
    omarchy_theme_list,
    omarchy_theme_current,
    omarchy_theme_set,
    # La carte, la lecture du paquet, les fichiers de plugin et de hook, et
    # des écritures qui attendent l'opérateur (2026-10-08) : l'agent n'avait
    # aucun moyen d'atteindre Omarchy depuis son conteneur. Son
    # `omarchy_config_write` est celui de `omarchy.agent`, qui attend
    # l'accord ; celui de `mcp.py` reste au Cockpit.
    *_OUTILS_OMARCHY_AGENT,
):
    if _tool not in _ALL_TOOLS_CORE:
        _ALL_TOOLS_CORE.append(_tool)

__all__ = [
    "omarchy_capabilities",
    "omarchy_config_backups",
    "omarchy_config_inventory",
    "omarchy_config_read",
    "omarchy_config_restore",
    "omarchy_health",
    "omarchy_plugin_inventory",
    "omarchy_shell_operation",
    "omarchy_theme_current",
    "omarchy_theme_list",
    "omarchy_theme_set",
]
