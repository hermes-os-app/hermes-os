"""Ce qui ne sert plus rend sa mémoire (2026-12-25) : modèles de voix, agent d'une conversation quittée."""
import asyncio
import time

import pytest

from backend.embeddings import client as embeddings
from backend.runtime import menage_memoire as menage
from backend.tests.test_sessions_de_mission import _registre


@pytest.fixture(autouse=True)
def _table_vide(monkeypatch):
    monkeypatch.setattr(menage, "_paresseux", {})


def test_un_modele_de_voix_inactif_est_rendu_une_seule_fois():
    rendus = []
    menage.toucher("whisper", lambda: rendus.append(1))
    assert menage.rendre_les_inactifs() == []
    plus_tard = time.monotonic() + menage.DELAI_S + 1
    assert menage.rendre_les_inactifs(maintenant=plus_tard) == ["whisper"]
    assert menage.rendre_les_inactifs(maintenant=plus_tard) == []
    assert rendus == [1]


def test_rien_n_est_rendu_pendant_une_conversation_avec_jarvis(monkeypatch):
    monkeypatch.setattr(embeddings, "voix_ouverte", lambda: True)
    menage.toucher("whisper", lambda: pytest.fail("rendu en pleine conversation"))
    assert menage.rendre_les_inactifs(maintenant=time.monotonic() + 1e6) == []


def test_whisper_de_jarvis_se_recharge_apres_avoir_ete_rendu(monkeypatch):
    import faster_whisper

    from backend.voice import oreille

    charges = []
    monkeypatch.setattr(faster_whisper, "WhisperModel", lambda *a, **k: charges.append(1) or object())
    monkeypatch.setattr(oreille, "_modele", None)
    premier = oreille.modele()
    assert oreille.modele() is premier
    menage.rendre_les_inactifs(maintenant=time.monotonic() + menage.DELAI_S + 1)
    assert oreille._modele is None
    assert oreille.modele() is not premier and len(charges) == 2


def test_une_conversation_quittee_rend_son_agent_sans_qu_une_autre_s_ouvre():
    """La purge n'avait lieu qu'à l'ouverture d'une autre session : la dernière du soir gardait son agent la nuit."""
    temps = [1000.0]
    registre, clients = _registre(horloge=lambda: temps[0])

    async def scenario():
        await registre.tour("conversation:c", "/ws", "x")
        await registre.tour("mission-1", "/ws", "x")
        temps[0] += 901.0
        return await registre.balayer()

    assert asyncio.run(scenario()) == 1
    assert [c.fermetures for c in clients] == [1, 0]


def test_une_session_en_plein_tour_n_est_jamais_balayee():
    """Le ménage passe chaque minute : un tour plus long que le délai perdrait son agent en route."""
    temps = [1000.0]
    registre, clients = _registre(horloge=lambda: temps[0])

    async def scenario():
        await registre.tour("conversation:c", "/ws", "x")
        registre._entrees["conversation:c"].en_tour = 1
        temps[0] += 10_000.0
        return await registre.balayer()

    assert asyncio.run(scenario()) == 0
    assert clients[0].fermetures == 0
