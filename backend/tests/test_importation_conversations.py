"""Reprendre ses conversations d'ailleurs (2026-12-26) : la branche affichée, sans la mécanique, et sans doublon."""
import io
import json
import zipfile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.conversation.conversation_store import SqliteConversationStore
from backend.conversation.importation import ImportRefuse, importer
from backend.memory.db import Base


@pytest.fixture
def store(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    Base.metadata.create_all(e)
    return SqliteConversationStore(sessionmaker(e))


def _n(role, texte, parent, **m):
    return {"parent": parent, "message": {"author": {"role": role}, "content": {"content_type": "text", "parts": [texte]}, "create_time": 1.7e9, **m}}


GPT = [{"id": "g1", "title": "Voyage", "create_time": 1.7e9, "update_time": 1.7e9 + 60, "current_node": "d", "mapping": {
    "r": {"parent": None, "message": None}, "s": _n("system", "caché", "r"), "a": _n("user", "Où aller ?", "s"),
    "b": _n("assistant", "abandonné", "a"), "t": _n("assistant", "search('x')", "a", recipient="browser"), "d": _n("assistant", "À Rome", "t")}}]
CLAUDE = [{"uuid": "c1", "name": "Recette", "created_at": "2025-01-01T10:00:00Z", "updated_at": "2025-01-01T10:05:00Z", "chat_messages": [
    {"sender": "human", "text": "Une tarte ?", "created_at": "2025-01-01T10:00:00Z"},
    {"sender": "assistant", "content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "Aux pommes"}], "created_at": "2025-01-01T10:01:00Z"}]}]


def _zip(doc, nom="export/conversations.json"):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(nom, json.dumps(doc))
    b.seek(0)
    return b


def test_chatgpt_garde_la_branche_affichee_et_sa_date(store):
    assert importer(_zip(GPT), store) == {"ajoutees": 1, "completees": 0, "deja_la": 0, "messages": 2}
    ligne = store.list_recent(limit=5)[0]
    s = store.load(ligne["session_id"])
    assert [m.content for m in s.messages] == ["Où aller ?", "À Rome"]
    assert ligne["title_custom"] == "Voyage" and s.updated_at.startswith("2023-11")


def test_claude_sans_la_reflexion(store):
    importer(io.BytesIO(json.dumps(CLAUDE).encode()), store)
    assert [m.content for m in store.load(store.list_recent(limit=1)[0]["session_id"]).messages] == ["Une tarte ?", "Aux pommes"]


def test_reimporter_ne_double_rien_et_complete(store):
    importer(_zip(CLAUDE), store)
    assert importer(_zip(CLAUDE), store)["deja_la"] == 1
    plus = json.loads(json.dumps(CLAUDE))
    plus[0]["chat_messages"].append({"sender": "human", "text": "Merci"})
    assert importer(_zip(plus), store) == {"ajoutees": 0, "completees": 1, "deja_la": 0, "messages": 1}


@pytest.mark.parametrize("flux", [io.BytesIO(b"bonjour"), io.BytesIO(b"{}"), io.BytesIO(b"[]"), _zip([], "autre.json")])
def test_un_autre_fichier_est_refuse_en_clair(store, flux):
    with pytest.raises(ImportRefuse):
        importer(flux, store)
