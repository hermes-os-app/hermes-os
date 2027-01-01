"""« Vérifier Hermes OS » (audit A16) : le modèle du résumé a manqué deux mois, et le seul contrôle qui aurait pu le dire
était une commande que rien ne lançait. Aucun contrôle réel ici : `diagnostiquer` est joué."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import diagnostic as d
from backend.api.routes import verification_generale as v


@pytest.fixture
def client(monkeypatch):
    appels = []

    def joue():
        appels.append(1)
        return [d.Constat("service", "hermes-os-backend.service", d.OK, "API", "ne pas montrer"),
                d.Constat("modèle", "service resume", d.ALERTE, "fichier absent", "install.sh"),
                d.Constat("fenêtre", "code_agentic", d.ECHEC, "GGUF absent", "le télécharger")]

    monkeypatch.setattr(d, "diagnostiquer", joue)
    monkeypatch.setattr(v, "_DERNIER", None)
    app = FastAPI()
    app.include_router(v.router, prefix="/api/v1")
    return TestClient(app), appels


def test_ce_qui_echoue_vient_en_tete_avec_son_action(client):
    c, _ = client
    dernier = c.post("/api/v1/system/verification-generale").json()["dernier"]
    assert [x["statut"] for x in dernier["constats"]] == ["echec", "alerte", "ok"]
    assert dernier["bilan"] == {"echec": 1, "alerte": 1, "ok": 1}
    assert dernier["constats"][0]["titre"] == "Modèle du rôle « Code en autonomie »"
    assert dernier["constats"][0]["action"] == "le télécharger"
    assert dernier["constats"][2]["action"] == "", "une ligne correcte n'a rien à demander"


def test_ouvrir_la_garde_ne_lance_aucun_controle(client):
    """L'écran interroge le dernier résultat ; s'il lançait le contrôle, chaque visite coûterait 4 s de processeur."""
    c, appels = client
    assert c.get("/api/v1/system/verification-generale").json() == {"dernier": None}
    assert appels == []
    c.post("/api/v1/system/verification-generale")
    assert c.get("/api/v1/system/verification-generale").json()["dernier"]["bilan"]["echec"] == 1
    assert len(appels) == 1


def test_chaque_role_du_catalogue_a_un_nom_clair():
    """Un rôle ajouté sans nom s'afficherait « code_agentic » dans la Garde."""
    from backend.core.config import roles_du_catalogue
    from backend.mobile import noms

    assert set(roles_du_catalogue()) <= set(noms.ROLES)
    assert {u for u, _, _ in d.SERVICES} <= set(v.SUJETS)


def test_reparer_relance_un_service_attendu_et_rien_d_autre(monkeypatch):
    """2026-12-26 : la Garde disait quoi taper dans un terminal. Elle relance ; le nouveau contrôle dit si cela a tenu."""
    import asyncio

    import pytest
    from fastapi import HTTPException

    from backend import diagnostic
    from backend.api.routes import verification_generale as vg

    etat = {"hermes-os-embedding.socket": diagnostic.ECHEC, "hermes-os-decide.socket": diagnostic.ALERTE,
            "hermes-os-backend.service": diagnostic.ECHEC}
    ordres: list[tuple[str, ...]] = []

    def systemctl(*args: str) -> str:
        ordres.append(args)
        etat[args[1]] = diagnostic.OK
        return ""

    monkeypatch.setattr(vg, "_DERNIER", None)
    monkeypatch.setattr(diagnostic, "diagnostiquer", lambda: [diagnostic.Constat("service", u, s, "r", "a") for u, s in etat.items()])
    monkeypatch.setattr(diagnostic, "_systemctl", systemctl)
    for interdit in ("hermes-os-decide.socket", "hermes-os-backend.service", "sshd.service", "--now x"):
        with pytest.raises(HTTPException):
            asyncio.run(vg.reparer(vg.Reparation(sujet=interdit)))
    assert ordres == []
    apres = asyncio.run(vg.reparer(vg.Reparation(sujet="hermes-os-embedding.socket")))["dernier"]
    assert ordres == [("start", "hermes-os-embedding.socket")]
    assert [c["statut"] for c in apres["constats"] if c["sujet"] == "hermes-os-embedding.socket"] == ["ok"]
