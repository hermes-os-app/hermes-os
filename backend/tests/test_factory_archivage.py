"""Ranger les essais bloqués sans rien perdre.

Incident du 2026-12-23 : « T'attend » annonçait 18 décisions, toutes des essais de banc bloqués aux noms identiques. Les
annuler les aurait clos pour de bon, les supprimer aurait perdu leurs mesures ; l'opérateur ne pouvait que les subir.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.factory import routes
from backend.factory.etats import Etat
from backend.factory.store import ArchivageRefuse, StoreFactory, archive_de
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def store(tmp_path):
    moteur = make_engine(str(tmp_path / "factory.db"))
    init_db(moteur)
    return StoreFactory(make_session_factory(moteur))


def _bloque(store, tmp_path, titre="Essai"):
    t = store.creer(titre=titre, demande="d", projet_id="p1", workspace=str(tmp_path), criteres=[],
                    contraintes=[], max_reprises=2, proprietaire="moi")
    store.mettre_a_jour(t["id"], changements={"verification": {"created": ["a.py"]}})
    return store.transitionner(t["id"], Etat.BLOCKED, raison="verdict_invalide", detail="sans verdict lisible")[0]


def test_archiver_garde_l_etat_les_mesures_et_la_date_puis_se_defait(store, tmp_path):
    avant = _bloque(store, tmp_path)
    range_ = store.archiver(avant["id"])
    assert archive_de(range_) is not None
    assert (range_["statut"], range_["raison_blocage"], range_["modifie_le"]) == (
        avant["statut"], avant["raison_blocage"], avant["modifie_le"])
    assert range_["changements"]["verification"] == {"created": ["a.py"]}
    rendu = store.archiver(avant["id"], False)
    assert archive_de(rendu) is None and rendu["changements"] == avant["changements"]


def test_un_travail_qui_avance_ne_se_range_pas(store, tmp_path):
    t = store.creer(titre="Vivant", demande="d", projet_id="p1", workspace=str(tmp_path), criteres=[],
                    contraintes=[], max_reprises=2, proprietaire="moi")
    with pytest.raises(ArchivageRefuse, match="bloqué ou suspendu"):
        store.archiver(t["id"])


def test_un_travail_archive_puis_debloque_redevient_visible_meme_s_il_se_bloque_encore(store, tmp_path):
    """Sans cela, un travail relancé depuis les archives tournerait, puis se bloquerait, sans apparaître nulle part."""
    t = _bloque(store, tmp_path)
    store.archiver(t["id"])
    assert archive_de(store.transitionner(t["id"], Etat.RECEIVED)[0]) is None
    assert archive_de(store.transitionner(t["id"], Etat.BLOCKED, raison="ressource")[0]) is None


@pytest.fixture
def client(store, monkeypatch):
    class Orchestrateur:
        def __init__(self) -> None:
            self.store = store

        def actif(self, tid: str) -> bool:
            return False

    monkeypatch.setattr(routes.service, "orchestrateur", lambda: Orchestrateur())
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


def test_la_route_range_un_lot_dit_ce_qu_elle_garde_et_la_liste_porte_la_marque(client, store, tmp_path):
    a, b = _bloque(store, tmp_path, "A"), _bloque(store, tmp_path, "B")
    vivant = store.creer(titre="C", demande="d", projet_id="p1", workspace=str(tmp_path), criteres=[],
                         contraintes=[], max_reprises=2, proprietaire="moi")
    r = client.post("/factory/travaux/archiver", json={"ids": [a["id"], b["id"], vivant["id"], "inconnu"]}).json()
    assert r["faits"] == [a["id"], b["id"]]
    assert {g["id"] for g in r["gardes"]} == {vivant["id"], "inconnu"}
    vus = {t["id"]: t["archive"] for t in client.get("/factory/travaux").json()}
    assert vus == {a["id"]: True, b["id"]: True, vivant["id"]: False}
    client.post("/factory/travaux/archiver", json={"ids": [a["id"]], "archiver": False})
    assert {t["id"]: t["archive"] for t in client.get("/factory/travaux").json()}[a["id"]] is False


def test_la_liste_ne_traine_ni_diff_ni_specification_la_fiche_les_garde(client, store, tmp_path):
    """Le 2026-12-23, `/factory/travaux` pesait 1,9 Mo pour 76 travaux, relus toutes les 5 à 30 s par l'Atelier."""
    t = _bloque(store, tmp_path)
    store.mettre_a_jour(t["id"], specification="S" * 5000,
                        changements={"verification": {"created": ["a.py"]}, "qualite": "mesuree", "diff": "D" * 50_000})
    ligne = client.get("/factory/travaux").json()[0]
    assert "specification" not in ligne and ligne["changements"] == {"verification": {"created": ["a.py"]}, "qualite": "mesuree"}
    fiche = client.get(f"/factory/travaux/{t['id']}").json()
    assert len(fiche["specification"]) == 5000 and len(fiche["changements"]["diff"]) == 50_000
