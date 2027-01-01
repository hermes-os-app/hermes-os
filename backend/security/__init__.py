"""Security, Sandbox & Trust Layer for Hermes OS (HOS-057)."""

from .agent_trust_engine import AgentTrustEngine
from .isolation_manager import IsolationManager
from .permission_manager import PermissionManager
from .security_engine import SecurityEngine
from .security_models import (
    AgentTrustScore,
    CapabilityToken,
    IsolationLevel,
    IsolationProfile,
    Permission,
    PermissionAction,
    ResourceType,
    SECURITY_EVENTS,
    SecurityEvent,
    SecurityPolicy,
    ThreatDetection,
    ThreatLevel,
    TrustLevel,
)
from .threat_detector import ThreatDetector

__all__ = [
    "AgentTrustEngine", "AgentTrustScore", "CapabilityToken", "IsolationLevel",
    "IsolationManager", "IsolationProfile", "Permission", "PermissionAction",
    "PermissionManager", "ResourceType", "SECURITY_EVENTS", "SecurityEngine",
    "SecurityEvent", "SecurityPolicy", "ThreatDetection", "ThreatDetector",
    "ThreatLevel", "TrustLevel",
]

# All existing callers of approvals.consume_approval now receive the same
# atomic one-shot implementation. Import this last so security model exports
# above are initialized before the compatibility bridge imports queue models.
from . import approval_atomic_bridge as _approval_atomic_bridge  # noqa: E402,F401
