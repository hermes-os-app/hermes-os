"""Specialized Hermes agents (HOS-054C+).

This package contains domain-specific agent implementations that
extend the core Hermes multi-agent system with specialized capabilities.

Current agents:
- OhMyPiAgent: coding agent using Oh My Pi MCP tools (LSP/DAP/AST)
"""

from .ohmypi import OhMyPiAgent, OhMyPiProfile, create_ohmypi_agent

__all__ = [
    "OhMyPiAgent",
    "OhMyPiProfile",
    "create_ohmypi_agent",
]
