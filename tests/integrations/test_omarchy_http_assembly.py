def test_omarchy_http_routes_are_attached_to_bridge_router() -> None:
    # Walking router.routes directly doesn't work on this FastAPI version:
    # a router included into another shows up as an opaque _IncludedRouter
    # wrapper, not flattened APIRoute objects with a .path — app.openapi()
    # is the stable, documented way to see every path actually served,
    # regardless of that internal representation.
    from backend.main import app

    paths = set(app.openapi()["paths"].keys())

    assert "/bridge/omarchy/themes" in paths
    assert "/bridge/omarchy/theme/current" in paths
    assert "/bridge/omarchy/theme/set" in paths


def test_omarchy_tools_are_registered_in_central_mcp_registry() -> None:
    from backend.mcp_server.server import get_tool_registry

    tools = get_tool_registry()

    assert "omarchy_health" in tools
    assert "omarchy_theme_list" in tools
    assert "omarchy_theme_current" in tools
    assert "omarchy_theme_set" in tools
