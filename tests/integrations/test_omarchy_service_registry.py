from backend.core.bootstrap.service_registry import SPECS_BY_KEY, resolve_build_order
from backend.core.integration.component_registry import ComponentCategory


def test_omarchy_is_declared_in_service_catalogue():
    spec = SPECS_BY_KEY["omarchy"]

    assert spec.name == "Omarchy Integration"
    assert spec.category is ComponentCategory.INTEGRATION
    assert spec.dependencies == ("event_dispatcher",)
    assert spec.route_binder is None
    assert "omarchy" in spec.capabilities
    assert callable(spec.factory)


def test_omarchy_builds_after_event_dispatcher():
    ordered = [spec.key for spec in resolve_build_order()]

    assert ordered.index("event_dispatcher") < ordered.index("omarchy")
