"""Ouvrir Dialogue prépare l'agent, la première lettre prépare le modèle (2026-12-23 : 76 s avant le premier mot).

Une avance ne doit ni coûter un travail en cours, ni faire échouer la question qui la rattrape."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.conversation import preparation as prep
from backend.ral.adapters.sessions_de_mission import SessionsDeMission


@pytest.fixture(autouse=True)
def _propre():
    prep.reset_pour_tests()
    yield
    prep.reset_pour_tests()


class _Client:
    ouverts = 0

    def __init__(self) -> None:
        self.ferme = False

    async def ouvrir(self, cwd, *, reprendre=""):
        _Client.ouverts += 1
        return SimpleNamespace(session_id=f"s{_Client.ouverts}", reprise=False)

    async def fermer(self):
        self.ferme = True


@pytest.mark.asyncio
async def test_parcourir_des_conversations_n_ouvre_pas_autant_d_agents(tmp_path):
    reg = SessionsDeMission(fabrique=_Client)
    for n in range(5):
        assert await reg.preparer(f"conversation:{n}", str(tmp_path)) == "ouverte"
    assert reg.sessions_ouvertes() == 1
    assert await reg.preparer("conversation:4", str(tmp_path)) == "deja"


@pytest.mark.asyncio
async def test_une_carte_tenue_ne_se_prend_pas_pour_une_simple_avance(monkeypatch):
    from backend.runtime import execution_lease

    decision = SimpleNamespace(model="tiel", num_ctx=65536)
    libre = SimpleNamespace(get_current_allocations=lambda: [])
    monkeypatch.setattr(execution_lease, "get_execution_scheduler",
                        lambda: SimpleNamespace(llama_server_tenu=lambda: SimpleNamespace(source="mission:m1")))
    assert "mission:m1" in await prep.charger_le_modele(decision, resource_manager=libre)
    monkeypatch.setattr(execution_lease, "get_execution_scheduler",
                        lambda: SimpleNamespace(llama_server_tenu=lambda: None))
    occupe = SimpleNamespace(get_current_allocations=lambda: ["run"])
    assert "réservée" in await prep.charger_le_modele(decision, resource_manager=occupe)
    assert "réservée" in await prep.charger_le_modele(decision, resource_manager=None)


@pytest.mark.asyncio
async def test_le_tour_reel_attend_la_meme_preparation_et_abandonne_une_autre(monkeypatch):
    fini = []

    async def _long(decision):
        try:
            await asyncio.sleep(0.05 if decision.model == "tiel" else 30)
            fini.append(decision.model)
        except asyncio.CancelledError:
            fini.append(f"{decision.model} abandonné")
            raise

    from backend.runtime import execution_lease

    monkeypatch.setattr(prep, "_charger", _long)
    monkeypatch.setattr(execution_lease, "get_execution_scheduler",
                        lambda: SimpleNamespace(llama_server_tenu=lambda: None))
    libre = SimpleNamespace(get_current_allocations=lambda: [])
    await prep.charger_le_modele(SimpleNamespace(model="tiel", num_ctx=1), resource_manager=libre)
    await prep.laisser_la_place("tiel")
    await prep.charger_le_modele(SimpleNamespace(model="bonsai", num_ctx=1), resource_manager=libre)
    await asyncio.sleep(0)
    await asyncio.wait_for(prep.laisser_la_place("tiel"), timeout=2)
    assert fini == ["tiel", "bonsai abandonné"]
