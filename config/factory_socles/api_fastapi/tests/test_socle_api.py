"""Le socle posé par Hermes OS : comptes et jeton. À adapter si la demande change une route ou un code de réponse."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(str(tmp_path / "test.db")))


def _jeton(client, email="a@exemple.fr", mot_de_passe="motdepasse"):
    client.post("/auth/register", json={"email": email, "password": mot_de_passe})
    return client.post("/auth/login", json={"email": email, "password": mot_de_passe}).json()["access_token"]


def test_inscription_puis_connexion(client):
    r = client.post("/auth/register", json={"email": "A@exemple.fr", "password": "motdepasse"})
    assert r.status_code == 201 and r.json()["email"] == "a@exemple.fr"
    assert client.post("/auth/register", json={"email": "a@exemple.fr", "password": "autremotdepasse"}).status_code == 409
    r = client.post("/auth/login", json={"email": "a@exemple.fr", "password": "motdepasse"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"
    assert client.post("/auth/login", json={"email": "a@exemple.fr", "password": "mauvais!"}).status_code == 401


@pytest.mark.parametrize("corps", [{"email": "pas-un-email", "password": "motdepasse"},
                                   {"email": "b@exemple.fr", "password": "court"}])
def test_inscription_invalide(client, corps):
    assert client.post("/auth/register", json=corps).status_code == 422


def test_le_mot_de_passe_n_est_jamais_stocke_en_clair(tmp_path):
    import sqlite3

    chemin = str(tmp_path / "clair.db")
    TestClient(create_app(chemin)).post("/auth/register", json={"email": "c@exemple.fr", "password": "motdepasse"})
    (stocke,) = sqlite3.connect(chemin).execute("select mot_de_passe from utilisateurs").fetchone()
    assert "motdepasse" not in stocke


def test_route_protegee(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer faux"}).status_code == 401
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {_jeton(client)}"})
    assert r.status_code == 200 and r.json()["email"] == "a@exemple.fr"
