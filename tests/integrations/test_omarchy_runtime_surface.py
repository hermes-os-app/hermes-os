from backend.integrations.omarchy import http, integration as omarchy_integration


class _Runtime:
    # environment/skill_registered: _health_payload() reads these directly
    # (build_omarchy_health_report(service.environment,
    # skill_registered=service.skill_registered)) in addition to
    # statistics() — a real OmarchyIntegration carries both.
    environment = object()
    skill_registered = True

    def statistics(self):
        return {
            "status": "ready",
            "ready": True,
            "available": True,
            "status_detail": "ready",
            "skill_registered": True,
            "cli_available": True,
            "skill_available": True,
        }


def test_omarchy_health_includes_runtime_owned_status(monkeypatch):
    monkeypatch.setattr(
        http,
        "build_omarchy_health_report",
        lambda _environment, **_kwargs: type("Report", (), {"to_dict": lambda self: {"status": "ready"}})(),
    )
    monkeypatch.setattr(http, "detect_omarchy", lambda: object())
    # monkeypatch on the module global (not http.bind_runtime_service) so
    # pytest reverts it after this test — bind_runtime_service() itself has
    # no unbind counterpart and previously leaked a bound service into every
    # later test in the suite that assumes an unbound runtime by default.
    monkeypatch.setattr(omarchy_integration, "_runtime_service", _Runtime())

    payload = http._health_payload()

    assert payload["runtime"]["status"] == "ready"
    assert payload["runtime"]["ready"] is True
    assert payload["runtime"]["skill_registered"] is True
