from backend.core.bootstrap import registry_seeding


class _Container:
    def __init__(self):
        self.services = {}

    def has(self, key):
        return key in self.services

    def register(self, key, service):
        self.services[key] = service


class _Report:
    def __init__(self):
        self.omarchy = 0
        self.skipped = {}


def test_seed_omarchy_registers_once(monkeypatch):
    container = _Container()
    report = _Report()
    sentinel = object()
    calls = []

    monkeypatch.setattr(
        registry_seeding,
        "logger",
        type("Logger", (), {"warning": staticmethod(lambda *args, **kwargs: None)})(),
    )
    monkeypatch.setattr(
        "backend.core.bootstrap.omarchy_service.make_omarchy",
        lambda _container: calls.append(True) or sentinel,
    )

    registry_seeding._seed_omarchy(container, report)
    registry_seeding._seed_omarchy(container, report)

    assert container.services["omarchy"] is sentinel
    assert report.omarchy == 1
    assert len(calls) == 1
