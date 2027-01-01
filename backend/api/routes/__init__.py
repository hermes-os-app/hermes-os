"""HTTP route package bootstrap.

The native Omarchy browser surface is attached to the existing Bridge router so
there is one mounted integration surface rather than a parallel top-level API.
Import failures are intentionally not swallowed: a broken integration must fail
assembly instead of quietly disappearing from the cockpit.
"""

from fastapi import APIRouter

from backend.api.routes.bridge import router as _bridge_router
from backend.api.routes.agent_control import router as _agent_control_router
from backend.integrations.omarchy.http import router as _omarchy_router

# agent_control.py follows bridge.py's own convention: full path baked into
# each decorator (/bridge/agent/sessions/live), so it mounts bare too.
_bridge_router.include_router(_agent_control_router)

# prefix="/bridge": omarchy/http.py's own routes are written bare
# (/omarchy/themes, not /bridge/omarchy/themes) — bridge.py's convention is
# to bake the full path into each decorator rather than rely on an
# APIRouter-level prefix, and include_router() only adds one if told to.
# Without it, these routes land at the site root instead of under the one
# mounted integration surface this module's own docstring describes, and
# frontend/src/services/omarchy-client.ts (which calls /bridge/omarchy/...
# exclusively) 404s against every one of them.
#
# health/capabilities are excluded from the bridge mount: backend/api/routes/
# system.py already serves them at /system/integrations/omarchy/health and
# /capabilities (what omarchy-client.ts actually calls), so nesting them
# again under /bridge would just add a second, uncalled path for the same
# data rather than fix a gap.
_OMARCHY_BRIDGE_EXCLUDED_PATHS = frozenset({"/omarchy/health", "/omarchy/capabilities"})
_omarchy_bridge_routes = APIRouter()
_omarchy_bridge_routes.routes.extend(
    route for route in _omarchy_router.routes
    if getattr(route, "path", "") not in _OMARCHY_BRIDGE_EXCLUDED_PATHS
)
_bridge_router.include_router(_omarchy_bridge_routes, prefix="/bridge")
