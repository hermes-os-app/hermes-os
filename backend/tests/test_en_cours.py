"""Tout ce qui tourne au même endroit, et la galerie des mini-pages (2026-12-27)."""
from __future__ import annotations

import pytest

from backend.applications import mini
from backend.conversation import routes_travaux, tours, travaux
from backend.conversation.ephemere import PREFIXE


@pytest.fixture()
def registre(monkeypatch, tmp_path):
    r = tours.RegistreTours()
    monkeypatch.setattr(tours, "registre", lambda: r)
    monkeypatch.setattr(travaux, "lister", lambda *_: [{"id": "w", "genre": "fond", "statut": "en_cours", "texte": "x"}, {"id": "v", "genre": "fond", "statut": "fini"}])
    monkeypatch.setattr(travaux, "_manager", lambda: type("M", (), {"get_session": staticmethod(lambda _: None)})())
    return r


def _tour(r, session, *evenements):
    t = tours.Tour(session, {"x-hermes-model": "qwen4"}, 0.0)
    for e in evenements:
        t.publier(e)
    r._tours[t.id] = t
    r._actifs[session] = t.id


def test_une_question_repondue_n_attend_plus(registre):
    pose = {"kind": "question_asked", "question": {"id": "q1", "question": "PDF ?", "choix": ["oui"]}}
    _tour(registre, "c1", pose)
    _tour(registre, "c2", pose, {"kind": "question_answered"})
    _tour(registre, "c3", {"kind": "approval_required", "approval": {"approval_id": "a1", "action": "npm test"}})
    d = routes_travaux.tout_ce_qui_tourne()
    par = {t["session_id"]: t for t in d["tours"]}
    assert par["c1"]["question"]["id"] == "q1" and "question" not in par["c2"] and par["c3"]["accord"]["approval_id"] == "a1"
    assert [t["id"] for t in d["travaux"]] == ["w"]


def test_une_conversation_ephemere_ne_montre_pas_son_titre(registre, monkeypatch):
    monkeypatch.setattr(travaux, "_manager", lambda: type("M", (), {"get_session": staticmethod(lambda _: object())})())
    _tour(registre, PREFIXE + "1")
    assert routes_travaux.tout_ce_qui_tourne()["tours"][0]["titre"] == "Conversation éphémère"


def test_une_page_retiree_quitte_la_galerie_et_reste_dans_sa_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(mini, "_fichier", lambda ident: tmp_path / f"{ident}.json")
    d = mini.deposer("Minuteur", "<p>3:00</p>")
    assert [p["titre"] for p in mini.lister()] == ["Minuteur"]
    mini.retirer(d["id"])
    assert mini.lister() == [] and mini.lire(d["id"])["html"] == "<p>3:00</p>"
    with pytest.raises(mini.ApplicationRefusee):
        mini.retirer(d["id"])
