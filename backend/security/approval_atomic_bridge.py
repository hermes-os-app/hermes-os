"""Compatibility bridge making the persistent approval queue atomic everywhere.

Existing callers use `approvals.consume_approval`. Replacing that public symbol
at package initialization keeps REST, MCP, tools and Aegis on one security
primitive without duplicating the queue model in each caller.
"""
from __future__ import annotations

from . import approvals
from .approval_atomic import consume_approval

approvals.consume_approval = consume_approval
