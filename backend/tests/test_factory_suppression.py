"""Un travail terminé se retire de la liste.

Incident du 2026-10-22 : un travail annulé ne pouvait plus rien devenir (un terminal ne se rouvre
pas) ; les essais s'accumulaient dans la liste sans qu'on puisse la nettoyer. Le workspace, lui,
n'est jamais touché : ce qui a été écrit sur le disque appartient au projet.
"""
from __future__ import annotations

import pytest

from backend.factory.etats import Etat
from backend.factory.store import StoreFactory, SuppressionRefusee, TravailIntrouvable
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def store(tmp_path):
    moteur = make_engine(str(tmp_path / "factory.db"))
    init_db(moteur)
    return StoreFactory(make_session_factory(moteur))


def _travail(store, tmp_path, titre="T"):
    return store.creer(titre=titre, demande="d", projet_id="p1", workspace=str(tmp_path), criteres=[],
                       contraintes=[], max_reprises=2, proprietaire="moi")


def test_un_travail_annule_se_supprime_avec_son_historique_et_pas_son_workspace(store, tmp_path):
    t = _travail(store, tmp_path)
    store.ouvrir_execution(t["id"], cycle=1, role="SPEC_WRITER")
    store.transitionner(t["id"], Etat.CANCELLED)
    (tmp_path / "index.html").write_text("<h1>x</h1>")
    store.supprimer(t["id"])
    with pytest.raises(TravailIntrouvable):
        store.lire(t["id"])
    assert store.transitions(t["id"]) == [] and store.executions(t["id"]) == []
    assert (tmp_path / "index.html").read_text() == "<h1>x</h1>"


def test_un_travail_vivant_ne_se_supprime_pas(store, tmp_path):
    t = _travail(store, tmp_path)
    with pytest.raises(SuppressionRefusee, match="annulez-le d'abord"):
        store.supprimer(t["id"])
    assert store.lire(t["id"])["id"] == t["id"]


def test_un_travail_attendu_par_un_programme_ouvert_ne_se_supprime_pas(store, tmp_path):
    t = _travail(store, tmp_path)
    store.transitionner(t["id"], Etat.CANCELLED)
    p = store.creer_programme(titre="Gros projet", demande="d", projet_id="p1", workspace=str(tmp_path),
                              jalons=[{"id": "j1", "titre": "a", "travail_id": t["id"], "statut": "en_cours"}])
    store.mettre_a_jour_programme(p["id"], statut="en_cours")
    with pytest.raises(SuppressionRefusee, match="Gros projet"):
        store.supprimer(t["id"])


@pytest.fixture
def api(store, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.factory import routes as froutes
    from backend.factory import service
    from backend.tests.test_software_factory import FauxExecuteur, _orch

    monkeypatch.setattr(service, "_orchestrateur", _orch(store, FauxExecuteur()))
    app = FastAPI()
    app.include_router(froutes.router, prefix="/api/v1")
    return TestClient(app)


def test_la_route_supprime_un_annule_et_refuse_un_vivant(api, store, tmp_path):
    mort, vivant = _travail(store, tmp_path, "mort"), _travail(store, tmp_path, "vivant")
    store.transitionner(mort["id"], Etat.CANCELLED)
    assert api.delete(f"/api/v1/factory/travaux/{vivant['id']}").status_code == 409
    assert api.delete(f"/api/v1/factory/travaux/{mort['id']}").json() == {"supprime": mort["id"]}
    assert api.get(f"/api/v1/factory/travaux/{mort['id']}").status_code == 404
    assert api.delete("/api/v1/factory/travaux/inconnu").status_code == 404


def test_le_nettoyage_retire_annules_et_echoues_mais_ni_les_vivants_ni_les_reussis(api, store, tmp_path):
    annule, echoue, vivant = (_travail(store, tmp_path, n) for n in ("a", "e", "v"))
    store.transitionner(annule["id"], Etat.CANCELLED)
    store.transitionner(echoue["id"], Etat.FAILED)
    r = api.post("/api/v1/factory/travaux/nettoyer", json={}).json()
    assert sorted(r["supprimes"]) == sorted([annule["id"], echoue["id"]]) and r["gardes"] == []
    assert [t["id"] for t in store.lister()] == [vivant["id"]]


def test_le_nettoyage_refuse_de_viser_un_etat_vivant(api):
    assert api.post("/api/v1/factory/travaux/nettoyer", json={"statuts": ["BUILDING"]}).status_code == 400
