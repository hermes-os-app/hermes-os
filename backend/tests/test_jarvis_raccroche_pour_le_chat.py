"""Jarvis silencieux rend la carte à l'opérateur qui écrit (nuit du 2026-12-30).

Le téléphone gardait le micro ouvert, sans que personne ne parle : le chat a été refusé deux fois en moins d'un dixième de seconde,
et il a fallu redémarrer Hermes OS. La voix gagne quand quelqu'un parle, pas quand un micro est resté ouvert.
"""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from backend.runtime.execution_lease import BailRefuse, pour_l_operateur
from backend.tests.test_jarvis_avant_la_factory import _ordo
from backend.voice import jarvis_direct


def _jarvis_ouvert(ordo, raccroche: bool = True):
    voix = ordo.accorder(model="omni", source="jarvis_voix", runtime_id="llamacpp-voix", num_ctx=4096, attente_s=0.0)
    appels = []

    def raccrocher() -> bool:
        appels.append(1)
        if raccroche:
            ordo.raccrocheurs.clear()
            ordo.liberer(voix)
        return raccroche

    ordo.raccrocheurs.append(raccrocher)
    return appels


def _chat(ordo, **k):
    return ordo.accorder(model="gyro", source="assistant:harnais", runtime_id="llamacpp", num_ctx=4096, si_refus="servir", **k)


def test_un_message_tape_fait_raccrocher_jarvis_et_part():
    ordo, _ = _ordo()
    appels = _jarvis_ouvert(ordo)
    with pour_l_operateur():
        bail = _chat(ordo)
    assert appels == [1] and bail.reservation == "réservée"


def test_un_travail_de_fond_ne_fait_pas_raccrocher():
    ordo, _ = _ordo()
    appels = _jarvis_ouvert(ordo)
    with pytest.raises(BailRefuse):
        ordo.accorder(model="gyro", source="routines_agent", runtime_id="llamacpp", num_ctx=4096, attente_s=0.0)
    assert not appels


def test_jarvis_en_pleine_reponse_garde_la_carte_et_le_chat_dit_pourquoi():
    ordo, _ = _ordo()
    _jarvis_ouvert(ordo, raccroche=False)
    with pour_l_operateur(), pytest.raises(BailRefuse, match="Hermes est en pleine conversation vocale"):
        _chat(ordo)


def test_la_demande_de_l_operateur_traverse_le_fil_de_l_ordonnanceur():
    """Le chat réserve depuis un autre fil (`accorder_async`) : la marque doit le suivre, et ne rien laisser derrière elle."""
    ordo, _ = _ordo()
    appels = _jarvis_ouvert(ordo)

    async def scenario():
        with pour_l_operateur():
            demande = asyncio.ensure_future(ordo.accorder_async(model="gyro", source="assistant:harnais", runtime_id="llamacpp",
                                                                num_ctx=4096, si_refus="servir"))
        return await demande

    assert asyncio.run(scenario()).reservation == "réservée" and appels == [1]


@pytest.mark.parametrize("parle_encore,attendu", [(3, True), (10 ** 6, False)])
def test_jarvis_finit_sa_phrase_avant_de_raccrocher(monkeypatch, parle_encore, attendu):
    monkeypatch.setattr(jarvis_direct, "FIN_DE_PHRASE_S", 0.6)
    reste = {"n": parle_encore}

    def occupe() -> bool:
        reste["n"] -= 1
        return reste["n"] >= 0

    async def scenario():
        demande, rendue = asyncio.Event(), asyncio.Event()
        raccrocher = jarvis_direct._raccrocheur(occupe, demande, rendue)
        assert raccrocher() is False, "appelé sur la boucle, il la bloquerait"
        resultat: list[bool] = []
        fil = threading.Thread(target=lambda: resultat.append(raccrocher()))
        fil.start()
        if attendu:
            await asyncio.wait_for(demande.wait(), 3)
            assert fil.is_alive(), "le chat attend que les modèles soient vraiment rendus"
            rendue.set()
        await asyncio.to_thread(fil.join, 5)
        assert demande.is_set() is attendu
        return resultat

    assert asyncio.run(scenario()) == [attendu]


def test_un_telephone_hors_reseau_n_empeche_pas_de_raccrocher():
    async def scenario():
        class Muet:
            async def receive(self):
                await asyncio.Event().wait()

        demande = asyncio.Event()
        fin = asyncio.ensure_future(demande.wait())
        asyncio.get_running_loop().call_later(0.05, demande.set)
        return await asyncio.wait_for(jarvis_direct._recevoir(Muet(), fin), 2)

    assert asyncio.run(scenario()) is None


def test_un_telephone_qui_se_rebranche_seul_ne_reprend_pas_la_carte(monkeypatch):
    import time

    from backend.voice import omni

    envoyes: list[dict] = []

    class Ws:
        scope = {"state": {"hermes_appareil": SimpleNamespace(id="a")}, "headers": []}
        query_params = {"reprise": "1", "session": "s1"}

        async def send_json(self, m):
            envoyes.append(m)

        async def close(self):
            envoyes.append({"type": "ferme"})

    monkeypatch.setattr(omni, "serveur_voix", lambda: SimpleNamespace(
        ouvrir=lambda: pytest.fail("aucun modèle ne doit se recharger")))
    monkeypatch.setitem(jarvis_direct._raccroche_le, "s1", time.monotonic())
    asyncio.run(jarvis_direct.servir(Ws()))
    assert [m["type"] for m in envoyes] == ["raccroche", "ferme"]


def test_fermer_jarvis_pendant_que_son_modele_charge_rend_la_carte(monkeypatch):
    """2026-12-30 : la connexion restait comptée ouverte, et le chat se voyait refuser la carte jusqu'au redémarrage."""
    from backend.voice import ecoute, omni

    class Serveur:
        def __init__(self, chargement: float):
            self.chargement, self.connexions = chargement, 0

        async def ouvrir(self):
            self.connexions += 1
            await asyncio.sleep(self.chargement)
            return "ws://omni"

        async def fermer(self):
            self.connexions -= 1

    class Ws:
        scope = {"state": {"hermes_appareil": SimpleNamespace(id="a", portees=())}, "headers": []}
        query_params = {"session": "s2"}
        app = None

        async def send_json(self, m):
            pass

        async def receive(self):
            await asyncio.sleep(0.05)
            return {"type": "websocket.disconnect", "code": 1000}

        async def close(self):
            pass

    async def conversation(*_a, **_k):
        async def rien(*_a, **_k):
            await asyncio.sleep(0)
        return SimpleNamespace(fermer=rien, evenements=rien, envoyer=rien)

    voix, cerveau = Serveur(0.0), Serveur(0.3)
    monkeypatch.setattr(omni, "serveur_voix", lambda: voix)
    monkeypatch.setattr(omni, "serveur_cerveau", lambda: cerveau)
    monkeypatch.setattr(jarvis_direct.SessionRealtime, "ouvrir", conversation)
    monkeypatch.setattr(jarvis_direct, "_preparer_l_oreille", lambda: None)
    # Personne ne parle ici : le détecteur de parole n'a rien à entendre, et son fichier n'est que sur le PC de l'opérateur.
    monkeypatch.setattr(ecoute, "DetecteurDeParole", lambda: SimpleNamespace(probabilite=lambda _trame: 0.0))
    monkeypatch.setattr(jarvis_direct.Direct, "_prechauffer", lambda *_: None)
    asyncio.run(asyncio.wait_for(jarvis_direct.servir(Ws()), 5))
    assert (voix.connexions, cerveau.connexions) == (0, 0)


def test_la_place_rendue_par_jarvis_est_attendue_avant_de_charger_le_chat():
    """2026-12-30 : le compteur de la carte se relit toutes les 2 s ; le chat partait « sans réservation », 4,97 Gio annoncés libres."""
    ordo, _ = _ordo()
    voix = ordo.accorder(model="omni", source="jarvis_voix", runtime_id="llamacpp-voix", num_ctx=4096, attente_s=0.0)

    def raccrocher() -> bool:
        ordo.raccrocheurs.clear()
        threading.Timer(0.6, ordo.liberer, [voix]).start()
        return True

    ordo.raccrocheurs.append(raccrocher)
    with pour_l_operateur():
        assert _chat(ordo).reservation == "réservée"
