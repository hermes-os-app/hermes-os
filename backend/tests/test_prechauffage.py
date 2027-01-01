"""backend/conversation/prechauffage.py — chantier Laya, 2026-09-27.

The incident each refusal prevents: the llama.cpp rotation holds one model,
so a speculative load on a keystroke would cut a running mission's model
out from under it for a sentence that may never be sent.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from backend.conversation.prechauffage import prechauffer


class _Agent:
    def __init__(self, model="m-code", charges=()):
        self.model = model
        self.charges = list(charges)
        self.demandes = []

    async def routing_decision(self, task_type):
        self.demandes.append(task_type)
        return SimpleNamespace(model=self.model, num_ctx=65536)

    async def modeles_charges(self):
        return self.charges


class _Manager:
    def __init__(self):
        self.profils = []

    async def ensure(self, profile):
        self.profils.append(profile)
        return True


class _Ressources:
    def __init__(self, allocations=()):
        self.allocations = list(allocations)

    def get_current_allocations(self):
        return self.allocations


def _run(message, **kw):
    kw.setdefault("laya", lambda _m: None)
    kw.setdefault("profile_resolver", lambda model, ctx: (model, ctx))
    return asyncio.run(prechauffer(message, **kw))


def test_loads_the_same_profile_the_real_turn_will_use():
    agent, manager = _Agent(), _Manager()
    r = _run("écris une fonction python qui trie une liste", agent=agent,
             resource_manager=_Ressources(), manager=manager)
    assert r.action == "charge"
    assert manager.profils == [("m-code", 65536)]
    assert agent.demandes == [r.task_type]


def test_never_swaps_while_a_run_holds_resources():
    manager = _Manager()
    r = _run("écris une fonction python qui trie une liste", agent=_Agent(),
             resource_manager=_Ressources([object()]), manager=manager)
    assert r.action == "refuse"
    assert manager.profils == []


def test_unreadable_occupation_refuses():
    class _Illisible:
        def get_current_allocations(self):
            raise RuntimeError("boom")

    manager = _Manager()
    r = _run("écris une fonction python qui trie une liste", agent=_Agent(),
             resource_manager=_Illisible(), manager=manager)
    assert r.action == "refuse"
    assert manager.profils == []


def test_already_resident_model_is_not_reloaded():
    manager = _Manager()
    r = _run("écris une fonction python qui trie une liste",
             agent=_Agent(charges=["m-code"]), resource_manager=_Ressources(), manager=manager)
    assert r.action == "deja_charge"
    assert manager.profils == []


def test_short_message_does_nothing():
    manager = _Manager()
    r = _run("salut", agent=_Agent(), resource_manager=_Ressources(), manager=manager)
    assert r.action == "refuse"
    assert manager.profils == []


def test_model_outside_llamacpp_rotation_is_refused():
    def _hors_catalogue(model, ctx):
        raise KeyError(model)

    manager = _Manager()
    r = _run("écris une fonction python qui trie une liste", agent=_Agent(),
             resource_manager=_Ressources(), manager=manager,
             profile_resolver=_hors_catalogue)
    assert r.action == "refuse"
    assert manager.profils == []
