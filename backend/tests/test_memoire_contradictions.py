"""Refonte Mémoire, étape 2 : une contradiction se consigne, l'opérateur tranche, rien ne se supprime."""
from __future__ import annotations

import pytest

from backend.memory import contradictions, episodic
from backend.memory.confiance import Origine, Provenance
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    engine = make_engine(str(tmp_path / "m.db"))
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def _m(session, texte):
    return episodic.add_memory(session, type_="decision", content=texte,
                               provenance=Provenance.depuis(Origine.HUMAIN, "test"))


def test_trancher_perime_le_perdant_sans_le_supprimer(session):
    a, b = _m(session, "constructeur : 27B"), _m(session, "constructeur : Tiel")
    c = contradictions.signaler(session, a.id, b.id, raison="deux constructeurs", par="modele:test")
    contradictions.trancher(session, c.id, garder_id=a.id)
    session.refresh(a), session.refresh(b)
    assert a.en_vigueur and not b.en_vigueur
    assert b.etat == "obsolete" and b.remplace_par == a.id and b.valide_jusqu_a is not None
    assert episodic.get_memory(session, b.id) is not None  # restaurable
    assert contradictions.ouvertes(session) == []


def test_la_meme_paire_ne_s_ouvre_pas_deux_fois_meme_inversee(session):
    a, b = _m(session, "x1"), _m(session, "x2")
    c1 = contradictions.signaler(session, a.id, b.id)
    assert contradictions.signaler(session, b.id, a.id).id == c1.id


def test_ecarter_laisse_les_deux_en_vigueur(session):
    a, b = _m(session, "y1"), _m(session, "y2")
    c = contradictions.signaler(session, a.id, b.id)
    contradictions.ecarter(session, c.id)
    session.refresh(a), session.refresh(b)
    assert a.en_vigueur and b.en_vigueur
    with pytest.raises(contradictions.ContradictionInvalide):
        contradictions.trancher(session, c.id, a.id)


def test_refus_gardien_inconnu_et_auto_contradiction(session):
    a, b = _m(session, "z1"), _m(session, "z2")
    c = contradictions.signaler(session, a.id, b.id)
    with pytest.raises(contradictions.ContradictionInvalide):
        contradictions.trancher(session, c.id, "autre")
    with pytest.raises(contradictions.ContradictionInvalide):
        contradictions.signaler(session, a.id, a.id)


def test_routes_signaler_lister_trancher(client):
    """Le chemin réel : l'opérateur signale, voit la paire, tranche ; le perdant devient obsolète."""
    a = client.post("/memory", json={"type": "decision", "content": "constructeur : 27B"}).json()
    b = client.post("/memory", json={"type": "decision", "content": "constructeur : Tiel"}).json()
    c = client.post("/memory/contradictions", json={"a_id": a["id"], "b_id": b["id"], "raison": "deux"}).json()
    assert [x["id"] for x in client.get("/memory/contradictions").json()] == [c["id"]]
    r = client.post(f"/memory/contradictions/{c['id']}/trancher", json={"garder_id": a["id"]})
    assert r.status_code == 200 and r.json()["statut"] == "tranchee"
    etats = {e["id"]: e["etat"] for e in client.get("/memory").json()}
    assert etats[b["id"]] == "obsolete" and etats[a["id"]] == "actif"
    assert client.get("/memory/contradictions").json() == []
    assert client.post(f"/memory/contradictions/{c['id']}/trancher", json={"garder_id": a["id"]}).status_code == 422
    assert client.post("/memory/contradictions/inconnue/ecarter").status_code == 404


# ── Étape 3 : la trace « pourquoi » ──

def test_chaque_service_a_l_agent_laisse_une_trace_avec_ses_voisins(session):
    from backend.memory import trace_service
    a, b = _m(session, "le cache ram est à 8 Gio"), _m(session, "le cache ram se réduit après campagne")
    servis = episodic.search_pour_agent(session, "cache ram")
    assert {e.id for e in servis} == {a.id, b.id}
    p = trace_service.pourquoi(session, a.id)
    assert p["servie"] == 1 and p["requetes"][0]["requete"] == "cache ram"
    assert [v["id"] for v in p["avec"]] == [b.id]


def test_une_memoire_jamais_servie_n_a_pas_de_trace(session):
    from backend.memory import trace_service
    a = _m(session, "jamais demandée")
    assert trace_service.pourquoi(session, a.id) == {"servie": 0, "derniere": None, "requetes": [], "avec": []}


def test_route_pourquoi(client):
    m = client.post("/memory", json={"type": "decision", "content": "budget cloud nul"}).json()
    assert client.get(f"/memory/{m['id']}/pourquoi").json()["servie"] == 0
    assert client.get("/memory/inconnue/pourquoi").status_code == 404
