"""Revenir dans une conversation : la phrase ne doit rien inventer, et résumer ne doit rien perdre (2026-12-27)."""
from __future__ import annotations

import asyncio

import pytest

from backend.conversation import contexte_du_tour, reprise, resume_fond, styles
from backend.conversation.conversation_manager import ConversationManager
from backend.conversation.conversation_models import Message, MessageRole


@pytest.fixture()
def mgr(monkeypatch):
    m = ConversationManager()
    monkeypatch.setattr(m, "_store_or_none", lambda: None)
    reprise._phrases.clear()
    return m


def _fil(mgr, n=6):
    s = mgr.create_session("u")
    s.messages = [Message(role=MessageRole.USER if i % 2 == 0 else MessageRole.HERMES, content=f"message numéro {i}") for i in range(n)]
    return s


def _petit_modele(monkeypatch, *reponses):
    suite, vus = list(reponses), []

    async def chat(*, messages, model="", num_ctx=0, schema=None):
        vus.append(messages)
        r = suite.pop(0) if len(suite) > 1 else suite[0]
        if isinstance(r, Exception):
            raise r
        return {"content": r}
    monkeypatch.setattr(resume_fond, "_chat", chat)
    return vus


def test_une_phrase_qui_invente_un_chiffre_ou_un_fichier_ne_s_affiche_pas(mgr, monkeypatch):
    s = _fil(mgr)
    _petit_modele(monkeypatch, '{"phrase": "Tu relisais rapport.pdf, il restait 48 pages."}')
    assert asyncio.run(reprise.ou_j_en_etais(s))["phrase"] == ""


def test_la_phrase_se_calcule_une_fois_et_le_plan_tient_sans_elle(mgr, monkeypatch):
    s = _fil(mgr)
    vus = _petit_modele(monkeypatch, '{"phrase": "Tu comptais les messages, il restait à finir."}')
    s.messages[-1].metadata["plan"] = {"etapes": [{"texte": "lire", "statut": "completed"}, {"texte": "écrire", "statut": "pending"}]}
    for _ in range(2):
        r = asyncio.run(reprise.ou_j_en_etais(s))
    assert r["phrase"].startswith("Tu comptais") and r["reste"] == ["écrire"] and len(vus) == 1
    s.messages.append(Message(role=MessageRole.USER, content="encore"))
    _petit_modele(monkeypatch, RuntimeError("éteint"))
    assert asyncio.run(reprise.ou_j_en_etais(s)) == {"phrase": "", "reste": ["écrire"]}


@pytest.mark.parametrize("sens, premier, dernier, combien", [("avant", "Résumé", "message numéro 5", 3), ("apres", "message numéro 0", "Résumé", 5)])
def test_resumer_ouvre_une_autre_conversation_et_l_original_reste(mgr, monkeypatch, sens, premier, dernier, combien):
    s = _fil(mgr)

    async def chat(**_):
        return {"content": "On comptait les messages, un par un, depuis le début."}
    monkeypatch.setattr(reprise, "_chat_du_moment", chat)
    neuve = mgr.get_session(asyncio.run(reprise.resumer_dans_une_autre(mgr, s.session_id, 4, sens)))
    assert premier in neuve.messages[0].content and dernier in neuve.messages[-1].content and len(neuve.messages) == combien
    assert len(s.messages) == 6


def test_sans_modele_rien_n_est_cree(mgr, monkeypatch):
    s = _fil(mgr)

    async def chat(**_):
        raise RuntimeError("éteint")
    monkeypatch.setattr(reprise, "_chat_du_moment", chat)
    avant = len(mgr._sessions)
    with pytest.raises(RuntimeError):
        asyncio.run(reprise.resumer_dans_une_autre(mgr, s.session_id, 4, "avant"))
    with pytest.raises(ValueError):
        asyncio.run(reprise.resumer_dans_une_autre(mgr, s.session_id, 1, "avant"))
    assert len(mgr._sessions) == avant


def test_le_resume_reste_dans_le_rattrapage_quand_la_suite_deborde(mgr):
    """Le plus ancien se coupe d'abord : c'était justement lui."""
    s = _fil(mgr, 0)
    s.messages = [Message(role=MessageRole.HERMES, content="**Résumé** : il veut du bleu", metadata={"resume_de": "x"}),
                  *[Message(role=MessageRole.USER, content=f"{i} " + "mot " * 2000) for i in range(6)], Message(role=MessageRole.USER, content="alors ?")]
    rendu = contexte_du_tour._rattrapage_pour_l_agent(mgr, s.session_id, "")
    assert "il veut du bleu" in rendu and "omis" in rendu


def test_un_style_inconnu_ne_change_rien():
    assert styles.pour_ce_message("court").strip() and styles.pour_ce_message("x") == styles.pour_ce_message(None) == styles.pour_ce_message(["court"]) == ""


def test_le_controle_de_securite_ne_peut_rien_ecrire():
    """Un contrôle qui corrige en passant ne prouve plus rien."""
    from backend.conversation.harnais import SUFFIXE_AUDIT, cle_de
    from backend.factory.roles import OUTILS_D_ECRITURE
    from backend.ral.adapters import sessions_de_mission

    cle = cle_de("p", "c1") + SUFFIXE_AUDIT
    assert {*OUTILS_D_ECRITURE, "delegate_task"} <= set(sessions_de_mission._outils_refuses(cle))
    assert not sessions_de_mission._outils_refuses(cle_de("p", "c1"))
