"""Runtime adapters — security wiring for concrete adapters.

Concrete adapters remain in their own modules. The ACP adapter additionally
gets the mandatory Aegis permission bridge installed at package import time so
there is no import path that can silently retain the historical local option
chooser.
"""

from backend.security import acp_bridge as _acp_bridge

__all__: list[str] = []
