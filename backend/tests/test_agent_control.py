from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes import agent_control


class _FakeSessions:
    def __init__(self, result: bool = True, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls: list[str] = []

    async def interrompre(self, cle: str) -> bool:
        self.calls.append(cle)
        if self.error is not None:
            raise self.error
        return self.result


class _FakeLiveSessions:
    def __init__(self, error: Exception | None = None):
        self.sessions = [
            {"cle": "projet:p1", "tours": 3, "inactivite_s": 5.0},
            {"cle": "mission:m2", "tours": 1, "inactivite_s": 0.5},
        ]
        self.error = error
        self.calls = 0

    async def sessions_actives(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.sessions


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(agent_control.router)
    return app


def test_liste_les_sessions_du_registre_vivant(monkeypatch):
    fake = _FakeLiveSessions()
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    response = client.get("/bridge/agent/sessions/live")

    assert response.status_code == 200
    assert response.json() == {
        "disponible": True,
        "erreur": None,
        "sessions": [
            {
                "cle": "projet:p1",
                "tours": 3,
                "inactivite_s": 5.0,
            },
            {
                "cle": "mission:m2",
                "tours": 1,
                "inactivite_s": 0.5,
            },
        ],
    }
    assert fake.calls == 1


def test_la_route_live_utilise_uniquement_l_accessor_public(monkeypatch):
    fake = _FakeLiveSessions()
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    body = client.get("/bridge/agent/sessions/live").json()

    assert body["sessions"] == fake.sessions
    assert fake.calls == 1


def test_liste_live_expose_une_panne_du_registre(monkeypatch):
    fake = _FakeLiveSessions(error=RuntimeError("registry unavailable"))
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    response = client.get("/bridge/agent/sessions/live")

    assert response.status_code == 503
    body = response.json()
    assert body["disponible"] is False
    assert body["sessions"] == []
    assert "registry unavailable" in body["erreur"]


def test_interruption_uses_canonical_registry(monkeypatch):
    fake = _FakeSessions(result=True)
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    response = client.post("/bridge/agent/sessions/projet:p1/interrupt")

    assert response.status_code == 200
    assert response.json() == {
        "applique": True,
        "erreur": None,
        "etat": "demande_envoyee",
    }
    assert fake.calls == ["projet:p1"]


def test_interruption_d_une_session_absente_est_un_resultat(monkeypatch):
    fake = _FakeSessions(result=False)
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    response = client.post("/bridge/agent/sessions/mission:m1/interrupt")

    assert response.status_code == 200
    assert response.json() == {
        "applique": False,
        "erreur": "aucune session agent vivante pour cette clé",
    }
    assert fake.calls == ["mission:m1"]


def test_interruption_refuse_une_cle_vide():
    client = TestClient(_app())
    response = client.post("/bridge/agent/sessions/%20/interrupt")

    assert response.status_code == 400
    assert response.json() == {
        "applique": False,
        "erreur": "clé de session vide",
    }


def test_interruption_expose_une_panne_du_registre(monkeypatch):
    fake = _FakeSessions(error=RuntimeError("gateway down"))
    monkeypatch.setattr(
        "backend.ral.adapters.sessions_de_mission.registre",
        lambda: fake,
    )

    client = TestClient(_app())
    response = client.post("/bridge/agent/sessions/projet:p1/interrupt")

    assert response.status_code == 503
    body = response.json()
    assert body["applique"] is False
    assert "gateway down" in body["erreur"]
    assert fake.calls == ["projet:p1"]
