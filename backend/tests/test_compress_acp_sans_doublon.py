"""`/compress` par ACP ne double plus le prompt système (run 8, 2026-10-07).

Hermes Agent 0.21.5 passait son prompt en cache comme `system_message` ;
le constructeur l'ajoutait par-dessus le prompt reconstruit : 21 815 →
43 632 caractères, et une compression qui coûtait plus qu'elle ne
rendait."""
from __future__ import annotations

import sys
import types

import pytest

from backend.ral.adapters import lanceur_agent


@pytest.fixture
def manuel(monkeypatch):
    vus = []
    module = types.ModuleType("agent.conversation_compression_manual")
    module.compress_now = lambda agent, history, request, system_message=None, **kw: vus.append(system_message)
    paquet = types.ModuleType("agent")
    paquet.conversation_compression_manual = module
    monkeypatch.setitem(sys.modules, "agent", paquet)
    monkeypatch.setitem(sys.modules, "agent.conversation_compression_manual", module)
    return module, vus


def test_le_prompt_en_cache_n_est_plus_reinjecte(manuel):
    module, vus = manuel
    assert lanceur_agent.corriger_compress_acp() == "correctif /compress posé"
    agent = types.SimpleNamespace(_cached_system_prompt="IDENTITÉ " * 2000)
    module.compress_now(agent, [], None, system_message=agent._cached_system_prompt)
    assert vus == [None]


def test_un_vrai_message_systeme_passe_tel_quel(manuel):
    module, vus = manuel
    lanceur_agent.corriger_compress_acp()
    agent = types.SimpleNamespace(_cached_system_prompt="prompt")
    module.compress_now(agent, [], None, system_message="consigne de l'appelant")
    assert vus == ["consigne de l'appelant"]


def test_le_correctif_ne_s_empile_pas(manuel):
    lanceur_agent.corriger_compress_acp()
    assert lanceur_agent.corriger_compress_acp() == "correctif /compress déjà posé"
