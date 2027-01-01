"""Jarvis passe avant un travail de la Factory (Factory v4, décision Q13 du 2026-11-12).

Avant : pendant un travail, la réservation d'Omni était refusée (le bail de la mission tenait la carte) et Jarvis retombait
sur la voix simple. Céder le bail ne suffisait pas : un bail cédé gardait sa réservation de VRAM.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.runtime.execution_lease import BailRefuse, CanonicalExecutionScheduler
from backend.runtime.resources.resource_manager import ResourceManager
from backend.runtime.resources.resource_models import GPUInfo

_GIO = 1024 ** 3


class _Carte:
    def __init__(self) -> None:
        self.occupee = 0

    def poll(self) -> GPUInfo:
        total = 16 * _GIO
        return GPUInfo(name="carte-test", vendor="amd", vram_total_bytes=total, vram_used_bytes=self.occupee,
                       vram_free_bytes=total - self.occupee, available=True)


def _ordo():
    evictions: list[int] = []
    ordo = CanonicalExecutionScheduler(
        ResourceManager(gpu_monitor=_Carte()), empreinte_gb=lambda m: {"gyro": 11.8, "omni": 6.0}.get(m, 1.0),
        resident=lambda: None, evincer=lambda: evictions.append(1), attente_s=0.3, sondage_s=0.05)
    return ordo, evictions


def test_la_factory_prete_la_carte_a_la_voix_puis_la_reprend():
    ordo, evictions = _ordo()
    mission = ordo.accorder(model="gyro", source="mission", runtime_id="llamacpp", num_ctx=4096)
    with pytest.raises(BailRefuse):  # 11,8 + 6 Gio : la voix ne tient pas à côté
        ordo.accorder(model="omni", source="jarvis_voix", runtime_id="llamacpp-voix", num_ctx=4096, attente_s=0.0)

    ordo.demander_la_carte_pour_la_voix(True)
    ordo.preter_a_la_voix(mission)
    assert evictions == [1] and ordo.carte_pretee_a_la_voix() and ordo.llama_server_tenu() is None
    voix = ordo.accorder(model="omni", source="jarvis_voix", runtime_id="llamacpp-voix", num_ctx=4096, attente_s=0.0)

    ordo.demander_la_carte_pour_la_voix(False)
    with pytest.raises(BailRefuse):  # la voix tient encore la carte (sa veille) : la Factory attend
        ordo.reprendre_apres_la_voix(mission, delai=0.0)
    ordo.liberer(voix)
    repris = ordo.reprendre_apres_la_voix(mission, delai=0.5)
    assert repris is not None and repris.lease_id == mission.lease_id and repris.allocation_id is not None
    assert not ordo.carte_pretee_a_la_voix() and ordo.llama_server_tenu() is repris

    # L'exécuteur libère l'objet qu'il garde : c'est la nouvelle réservation qui est rendue, sans fuite.
    ordo.liberer(mission)
    ordo.liberer(ordo.accorder(model="gyro", source="mission", runtime_id="llamacpp", num_ctx=4096, attente_s=0.0))


def test_un_tour_fini_pendant_le_pret_ne_renait_pas():
    ordo, _ = _ordo()
    mission = ordo.accorder(model="gyro", source="mission", runtime_id="llamacpp", num_ctx=4096)
    ordo.preter_a_la_voix(mission)
    ordo.liberer(mission)  # travail annulé pendant la session vocale
    assert ordo.reprendre_apres_la_voix(mission) is None and not ordo.carte_pretee_a_la_voix()


def test_le_relais_attend_la_fin_de_la_voix_et_reprend_le_modele(monkeypatch):
    from backend.runtime import execution_lease, relais_agent

    journal: list[str] = []
    voix = {"demandee": True}

    class Ordo:
        def voix_demandee(self):
            return voix["demandee"]

        def preter_a_la_voix(self, bail):
            journal.append(f"prete {bail}")
            voix["demandee"] = False  # la session vocale finit pendant le prêt

        def reprendre_apres_la_voix(self, bail, delai):
            journal.append(f"reprend {bail}")
            return "bail-repris"

    async def servir(bail, modele, fenetre=0):
        journal.append(f"sert {modele} sous {bail}")

    async def vite(_s):
        return None

    monkeypatch.setattr(execution_lease, "get_execution_scheduler", lambda: Ordo())
    monkeypatch.setattr(relais_agent, "servir_sous_bail", servir)
    monkeypatch.setattr(relais_agent.asyncio, "sleep", vite)
    session = SimpleNamespace(cle="travail:fact_x:FACTORY_BUILDER", bail="bail-mission")
    asyncio.run(relais_agent._ceder_la_carte_si_la_voix_attend(session, "gyro"))
    assert journal == ["prete bail-mission", "reprend bail-mission", "sert gyro sous bail-repris"]
    assert session.bail == "bail-repris"
    assert relais_agent.temps_prete_sous("fact_x", 0.0) >= 0.0
    assert any(cle == session.cle for cle, _, _ in relais_agent._prets)


def test_le_delai_d_un_role_ne_court_pas_pendant_le_pret(monkeypatch):
    from backend.factory import execution
    from backend.runtime import execution_lease

    ordo = SimpleNamespace(llama_server_tenu=lambda: None, carte_pretee_a_la_voix=lambda: True)
    monkeypatch.setattr(execution_lease, "get_execution_scheduler", lambda: ordo)
    assert execution._carte_prise_ailleurs()


def test_jarvis_attend_la_factory_puis_ouvre_omni(monkeypatch):
    from backend.runtime import relais_agent
    from backend.voice import jarvis_direct

    envoyes, demandes = [], []
    pret = {"n": 0}

    class Ordo:
        def demander_la_carte_pour_la_voix(self, actif):
            demandes.append(actif)

        def carte_pretee_a_la_voix(self):
            pret["n"] += 1
            return pret["n"] >= 2

    class Ws:
        async def send_json(self, m):
            envoyes.append(m)

    class Serveur:
        async def ouvrir(self):
            return "ws://omni"

    async def vite(_s):
        return None

    monkeypatch.setattr(jarvis_direct.asyncio, "sleep", vite)
    monkeypatch.setattr(relais_agent, "bail_de_la_factory", lambda: "bail-mission")
    assert asyncio.run(jarvis_direct._attendre_la_factory(Ws(), Serveur(), Ordo())) == "ws://omni"
    assert demandes == [True] and envoyes[0]["type"] == "patiente"

    monkeypatch.setattr(relais_agent, "bail_de_la_factory", lambda: None)  # rien à faire céder : voix simple, sans attendre
    assert asyncio.run(jarvis_direct._attendre_la_factory(Ws(), Serveur(), Ordo())) is None
