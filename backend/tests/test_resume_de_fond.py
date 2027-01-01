"""Résumé des anciens tours sur le service CPU (2026-09-28).

Incident : `rafraichir_resume` n'avait aucun appelant. Passé
`MAX_HISTORY_MESSAGES`, les premiers messages d'une conversation — souvent
ceux qui posent le sujet — étaient coupés et annoncés perdus au lieu d'être
résumés. Ces tests tiennent le branchement et ses trois pièges : un résumé
complet relancé à chaque tour, un historique qui dépasse la fenêtre du
modèle qui résume, et des messages perdus entre deux résumés.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.conversation import resume_fond
from backend.conversation.conversation_manager import ConversationManager



@pytest.fixture(autouse=True)
def resume_actif_pour_ces_tests(monkeypatch):
    """Le service de résumé est retiré par défaut (2026-10-31) ; ces tests exercent la fonctionnalité réactivée."""
    from backend.core.config import get_settings

    monkeypatch.setenv("RESUME_ACTIF", "1")
    get_settings.cache_clear()
    yield
    monkeypatch.delenv("RESUME_ACTIF", raising=False)
    get_settings.cache_clear()

@pytest.fixture
def mgr(tmp_path):
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    return ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))


def _remplir(mgr, n: int, session_id: str = "") -> str:
    debut = len(mgr.get_session(session_id).messages) // 2 if session_id else 0
    for i in range(debut, debut + n):
        session_id, _, _ = mgr.begin_stream(session_id, f"question {i}")
        mgr.finish_stream(session_id, f"réponse {i}")
    return session_id


class _Chat:
    def __init__(self):
        self.appels: list[str] = []

    async def __call__(self, *, messages, model, num_ctx):
        self.appels.append(messages[-1]["content"])
        return {"content": f"résumé n°{len(self.appels)}"}


def test_resume_incremental_par_paquets(mgr):
    sid = _remplir(mgr, 14)  # 28 messages : 8 hors de la fenêtre de 20
    chat = _Chat()
    assert asyncio.run(mgr.rafraichir_resume(sid, chat=chat, model="m", pas=8))
    assert "question 0" in chat.appels[0]

    _remplir(mgr, 2, sid)  # 4 de plus sortis : sous le pas, rien ne part
    assert not asyncio.run(mgr.rafraichir_resume(sid, chat=chat, model="m", pas=8))
    assert len(chat.appels) == 1

    _remplir(mgr, 2, sid)  # 8 de plus : le résumé se refait, incrémental
    assert asyncio.run(mgr.rafraichir_resume(sid, chat=chat, model="m", pas=8))
    second = chat.appels[1]
    assert "résumé n°1" in second, "le résumé précédent doit être repris"
    assert "question 0" not in second, "l'ancien historique ne doit pas être renvoyé"


def test_aucun_message_perdu_entre_deux_resumes(mgr):
    sid = _remplir(mgr, 14)
    asyncio.run(mgr.rafraichir_resume(sid, chat=_Chat(), model="m", pas=8))
    _remplir(mgr, 2, sid)  # sortis de la fenêtre, pas encore résumés

    session = mgr.get_session(sid)
    textes = [m["content"] for m in mgr.build_model_messages(session)]
    assert any("résumé n°1" in t for t in textes)
    for i in range(4, 16):
        assert f"question {i}" in textes, f"question {i} a disparu"


def test_planifier_une_seule_fois_par_session(mgr, monkeypatch):
    sid = _remplir(mgr, 14)
    appels = []

    async def lent(*, messages, model, num_ctx):
        appels.append(1)
        await asyncio.sleep(0.05)
        return {"content": "ok"}

    monkeypatch.setattr(resume_fond, "_chat", lent)

    async def scenario():
        assert resume_fond.planifier(mgr, sid)
        assert not resume_fond.planifier(mgr, sid), "un résumé tourne déjà"
        await asyncio.gather(*list(resume_fond._taches))

    asyncio.run(scenario())
    assert appels == [1]
    assert mgr.get_session(sid).context.history_summary == "ok"


def test_service_absent_la_troncature_reste_annoncee(mgr, monkeypatch):
    sid = _remplir(mgr, 14)

    async def panne(**_):
        raise ConnectionError("service de résumé arrêté")

    monkeypatch.setattr(resume_fond, "_chat", panne)

    async def scenario():
        resume_fond.planifier(mgr, sid)
        await asyncio.gather(*list(resume_fond._taches))

    asyncio.run(scenario())
    textes = [m["content"] for m in mgr.build_model_messages(mgr.get_session(sid))]
    assert any("ne sont pas disponibles" in t for t in textes)


def test_etat_dit_ce_que_le_modele_voit_de_son_passe(mgr):
    """Visibilité (2026-09-28) : sans résumé, les anciens messages sont
    coupés et l'état le dit ; après, il compte les résumés et les messages
    transmis tels quels en attendant le prochain paquet."""
    sid = _remplir(mgr, 14)
    e = resume_fond.etat(mgr, sid)
    assert (e["anciens"], e["resumes"], e["tronques"], e["gardes"]) == (8, 0, 8, 20)

    asyncio.run(mgr.rafraichir_resume(sid, chat=_Chat(), model="m", pas=8))
    _remplir(mgr, 2, sid)
    e = resume_fond.etat(mgr, sid, avec_texte=True)
    assert (e["anciens"], e["resumes"], e["en_attente"], e["tronques"]) == (12, 8, 4, 0)
    assert e["texte"] == "résumé n°1"
    assert e["en_cours"] is False


def test_route_context_porte_l_etat_du_resume(mgr, monkeypatch):
    from backend.conversation import routes

    monkeypatch.setattr(routes, "_get_manager", lambda: mgr)
    sid = _remplir(mgr, 3)
    reponse = routes.handle_get_context(sid)
    assert reponse["resume"]["anciens"] == 0
    assert reponse["resume"]["texte"] == ""


def test_rien_a_resumer_ne_se_declare_pas_en_cours(mgr):
    """Mesuré en réel le 2026-09-28 : chaque tour rapportait `en_cours`
    dès le premier message, le temps que la tâche planifiée découvre
    qu'elle n'avait rien à faire — l'interface aurait affiché « résumé en
    cours… » à tort."""
    sid = _remplir(mgr, 3)

    async def scenario():
        assert not resume_fond.planifier(mgr, sid)
        return resume_fond.etat(mgr, sid)["en_cours"]

    assert asyncio.run(scenario()) is False
