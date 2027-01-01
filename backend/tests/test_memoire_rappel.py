"""Étape 5 : un rappel s'explique en une phrase, et ce qui a servi ou est trop récent ne remonte pas."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from backend.memory import episodic, rappel
from backend.memory.confiance import Origine, Provenance
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    engine = make_engine(str(tmp_path / "m.db"))
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def _m(session, texte, type_="idee", jours=0, origine=Origine.HUMAIN):
    e = episodic.add_memory(session, type_=type_, content=texte,
                            provenance=Provenance.depuis(origine, "test"))
    e.created_at = datetime.now(UTC) - timedelta(days=jours)
    session.commit()
    return e


def test_trois_motifs_ordonnes_et_les_recents_sont_ignores(session):
    d = _m(session, "banc de rappel à 5 paliers", "decision", jours=9)
    z = _m(session, "idée de cadeau", jours=20)
    v = _m(session, "tutoiement", jours=200)
    v.verifie_le = datetime.now(UTC) - timedelta(days=100)
    _m(session, "récente", jours=1)
    session.commit()
    r = rappel.candidats(session)
    assert [(x["id"], x["motif"]) for x in r] == [(d.id, "decision_sans_suite"), (v.id, "a_reverifier"), (z.id, "dormante")]


def test_un_souvenir_deja_servi_ne_revient_pas(session):
    z = _m(session, "cache ram réduit", jours=30)
    episodic.search_pour_agent(session, "cache ram")
    assert z.id not in [x["id"] for x in rappel.candidats(session)]


def test_route_rappel(client):
    assert client.get("/memory/rappel").json() == []


def test_lie_a_l_actuel_passe_avant_le_reste_et_ne_repete_pas_le_jour_meme(session):
    liee = _m(session, "le cache ram de llama-server se réduit après la campagne", jours=3)
    dormante = _m(session, "idée de cadeau", jours=30)
    r = rappel.candidats(session, contexte="réduire le cache ram de llama-server")
    assert [(x["id"], x["motif"]) for x in r][:2] == [(liee.id, "lie_a_l_actuel"), (dormante.id, "dormante")]
    episodic.search_pour_agent(session, "cache ram")  # servie à l'instant : plus de rappel aujourd'hui
    assert liee.id not in [x["id"] for x in rappel.candidats(session, contexte="cache ram llama-server")]


def test_un_rappel_par_jour_jamais_le_meme_deux_fois_dans_la_semaine(session, tmp_path):
    from backend.memory import rappel_du_jour
    _m(session, "idée de cadeau", jours=30)
    _m(session, "carnet de recettes", jours=40)
    f = tmp_path / "rappels.json"
    # Les souvenirs sont datés d'aujourd'hui : une date écrite en dur a fait échouer ce test dès qu'elle a vieilli.
    j1 = datetime.now().replace(hour=9, minute=0)
    t1 = rappel_du_jour.choisir(session, j1, chemin=f)
    assert t1 and t1.startswith("Ça dort depuis un moment")
    assert rappel_du_jour.choisir(session, j1, chemin=f) is None            # même jour : rien
    t2 = rappel_du_jour.choisir(session, j1 + timedelta(days=1), chemin=f)
    assert t2 and t2 != t1                                                  # lendemain : l'autre souvenir
    assert rappel_du_jour.choisir(session, j1 + timedelta(days=2), chemin=f) is None  # plus rien de neuf
