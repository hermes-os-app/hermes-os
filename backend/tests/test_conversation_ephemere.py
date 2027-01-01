"""Une conversation éphémère ne laisse rien (2026-12-26) : ni ligne en base, ni souvenir, ni session chez l'agent."""
import asyncio
import json

import pytest

from backend.conversation import ephemere, harnais
from backend.conversation.conversation_manager import ConversationManager
from backend.conversation.conversation_models import Message, MessageRole


class Magasin:
    def __init__(self):
        self.ecrits = []

    def sync(self, session):
        self.ecrits.append(session.session_id)

    def load(self, _sid):
        return None

    def delete(self, _sid):
        return False

    def annoter(self, _sid, **_champs):
        return None


@pytest.fixture
def traces(tmp_path, monkeypatch):
    f = tmp_path / "ephemeres.json"
    monkeypatch.setattr(ephemere, "_fichier", lambda: f)
    return f


def _manager():
    m = ConversationManager()
    m._store, m._store_ready = Magasin(), True
    return m


def test_rien_n_est_ecrit_en_base():
    m = _manager()
    for eph in (True, False):
        s = m.create_session(ephemere=eph)
        s.messages.append(Message(role=MessageRole.USER, content="secret"))
        m._persist(s)
        assert ephemere.est_ephemere(s.session_id) is eph
        assert (s.session_id in m._store.ecrits) is not eph


def test_une_branche_reste_ephemere():
    m = _manager()
    s = m.create_session(ephemere=True)
    s.messages.append(Message(role=MessageRole.USER, content="secret"))
    assert ephemere.est_ephemere(m.brancher(s.session_id, 1).session_id)
    assert m._store.ecrits == []


def test_effacee_de_la_memoire():
    m = _manager()
    s = m.create_session(ephemere=True)
    assert m.delete_session(s.session_id) and m.get_session(s.session_id) is None


def test_pas_evincee_en_pleine_conversation():
    m = _manager()
    s = m.create_session(ephemere=True)
    s.updated_at = "2000-01-01T00:00:00+00:00"
    m._max_sessions = 2
    for _ in range(4):
        m.create_session()
    assert m.get_session(s.session_id) is not None


def test_l_agent_n_a_pas_sa_memoire():
    from backend.ral.adapters.sessions_de_mission import _sans_memoire

    assert _sans_memoire(harnais.cle_de("", ephemere.PREFIXE + "abc"))
    assert not _sans_memoire(harnais.cle_de("", "conv_abc"))


def test_la_cle_de_l_agent_se_ferme_par_ce_prefixe():
    sid = ephemere.PREFIXE + "abc"
    assert harnais.cle_de("", sid).startswith(f"conversation:{sid}")


def test_aucun_souvenir_extrait(monkeypatch):
    from backend.memory import extraction_faits

    monkeypatch.setattr(extraction_faits, "activee", lambda: True)
    monkeypatch.setattr(extraction_faits, "a_faire", lambda *_: True)

    async def essai():
        return extraction_faits.planifier(None, ephemere.PREFIXE + "abc")

    assert asyncio.run(essai()) is False


def test_les_traces_de_l_agent_s_effacent_et_un_echec_se_reprend(traces, monkeypatch):
    sid = ephemere.PREFIXE + "abc"
    ephemere.noter_session_agent("conv_normale", "autre")
    ephemere.noter_session_agent(sid, "s1")
    ephemere.noter_session_agent(sid, "s1")
    ephemere.noter_session_agent(sid, "s2")
    assert json.loads(traces.read_text()) == {sid: ["s1", "s2"]}
    monkeypatch.setattr(ephemere, "_effacer_chez_l_agent", lambda i: i == "s1")
    assert ephemere.effacer_traces(sid) == 1
    assert json.loads(traces.read_text()) == {sid: ["s2"]}
    monkeypatch.setattr(ephemere, "_effacer_chez_l_agent", lambda _i: True)
    assert ephemere.reprendre_les_oublis() == 1
    assert not traces.exists()


def test_par_les_routes_la_liste_ne_la_montre_pas(traces):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.conversation import routes

    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as c:
        prefixe = routes.router.prefix
        sid = c.post(f"{prefixe}/start", json={"ephemere": True}).json()["session_id"]
        assert ephemere.est_ephemere(sid)
        assert c.get(f"{prefixe}/{sid}").json()["success"]
        assert sid not in c.get(f"{prefixe}/sessions").text
        assert c.delete(f"{prefixe}/{sid}").json()["deleted"]
        assert c.get(f"{prefixe}/{sid}").json()["status"] == "unknown"


def test_souvenirs_montres_seulement_quand_ils_sont_partis():
    from backend.knowledge.compilateur import souvenirs_montres

    r = {"envoye_ce_tour": True, "elements": [
        {"etat": "complet", "texte": "a", "source": {"memory_id": 3, "project_id": "p"}},
        {"etat": "omis", "source": {"memory_id": 4}},
        {"etat": "complet", "source": {"doc_id": "d"}}]}
    assert souvenirs_montres(r) == [{"id": "3", "texte": "a", "projet": "p"}]
    assert souvenirs_montres({**r, "envoye_ce_tour": False}) == [] == souvenirs_montres({})
