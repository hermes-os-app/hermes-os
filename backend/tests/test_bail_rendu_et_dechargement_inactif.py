"""Un modèle resté en carte toute la nuit (2026-10-09).

L'incident : un effleurement du micro sur le téléphone a envoyé 0,36 s de
silence, que Whisper a transcrit « Sous-titres réalisés par la communauté
d'Amara.org » ; le tour est parti, a pris son bail sur Ornith, puis a été
annulé pendant le chargement du modèle. Le bail n'était rendu que dans le
`finally` du flux, qui ne commence qu'après la mise en service : une
annulation (`CancelledError`) ou un client parti (`GeneratorExit`) avant
lui laissaient le bail orphelin. Le Runtime refusait alors de décharger un
modèle « tenu », et rien d'autre ne le déchargeait jamais.

Deux corrections, deux familles de tests : le bail est rendu quelle que
soit la sortie du tour, et llama-server se décharge après une inactivité.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.conversation import chemin_du_tour, tour_par_l_agent
from backend.runtime import dechargement_inactif
from backend.runtime import execution_lease
from backend.tests.test_execution_lease import _ordo
from backend.tests.test_harnais_routage import _decision


# ── Le bail est rendu quelle que soit la sortie du tour ─────────────────

@pytest.fixture
def tour(monkeypatch, tmp_path):
    """Un tour du harnais dont la mise en service du modèle ne finit pas —
    le moment exact où l'opérateur a annulé."""
    from backend.conversation.conversation_manager import ConversationManager
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.memory.db import init_db, make_engine, make_session_factory

    ordo, *_ = _ordo()
    monkeypatch.setattr(execution_lease, "get_execution_scheduler", lambda: ordo)
    en_service = asyncio.Event

    etat = SimpleNamespace(ordo=ordo, chargement=None)

    async def _servir(bail, modele, fenetre=0):
        etat.chargement.set()
        await asyncio.Event().wait()  # le chargement d'Ornith, interminable ici

    monkeypatch.setattr(tour_par_l_agent, "_servir_sous_bail", _servir)
    engine = make_engine(str(tmp_path / "conv.db"))
    init_db(engine)
    mgr = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
    session_id, model_messages, intent = mgr.begin_stream(
        "", "Sous-titres réalisés par la communauté d'Amara.org")

    async def demarrer():
        etat.chargement = en_service()
        reponse = await tour_par_l_agent._repondre_par_le_harnais(
            mgr, session_id, "Sous-titres réalisés par la communauté d'Amara.org",
            intent, model_messages, project_id=None, project_root=str(tmp_path),
            resolution=SimpleNamespace(task_type="conversation", source="regles",
                                       explanation=""),
            decision=_decision(), id_explication="d-1")
        return reponse.body_iterator

    etat.demarrer = demarrer
    return etat


def test_un_tour_annule_pendant_le_chargement_rend_son_bail(tour):
    async def scenario():
        flux = await tour.demarrer()

        async def lire():
            async for _ in flux:
                pass

        tache = asyncio.ensure_future(lire())
        await asyncio.wait_for(tour.chargement.wait(), 5)
        assert tour.ordo._actifs, "le tour aurait dû tenir un bail pendant le chargement"
        tache.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tache

    asyncio.run(scenario())
    assert tour.ordo._actifs == {}


def test_un_client_parti_avant_le_premier_mot_rend_son_bail(tour):
    """Le téléphone qui passe en arrière-plan : le flux est refermé à son
    `yield`, sans exception ordinaire."""
    async def scenario():
        flux = await tour.demarrer()
        lignes = []
        async for ligne in flux:
            lignes.append(ligne)
            if "mise en service" in ligne:
                break
        assert tour.ordo._actifs
        await flux.aclose()

    asyncio.run(scenario())
    assert tour.ordo._actifs == {}


def test_un_bail_accorde_apres_l_annulation_est_rendu_aussitot():
    """L'accord tourne dans un fil (jusqu'à 10 s d'attente) qui finit même
    si le tour est annulé entre-temps : le bail arrivé trop tard est rendu."""
    rendus = []
    ordo = SimpleNamespace(liberer=rendus.append)

    async def scenario():
        demande = asyncio.get_running_loop().create_future()
        demande.add_done_callback(chemin_du_tour._rendre_si_accorde(ordo))
        demande.set_result("bail-orphelin")
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert rendus == ["bail-orphelin"]


# ── llama-server se décharge après une inactivité ────────────────────────

def test_l_ordonnanceur_dit_depuis_quand_llama_server_est_inactif():
    ordo, *_ = _ordo()
    bail = ordo.accorder(model="ornith", source="assistant:harnais",
                         runtime_id="llamacpp", num_ctx=4096)
    assert ordo.llama_server_inactif_depuis_s() is None
    ordo.liberer(bail)
    assert 0 <= ordo.llama_server_inactif_depuis_s() < 5


class _Ordo:
    def __init__(self, inactif):
        self.inactif = inactif

    def llama_server_inactif_depuis_s(self):
        return self.inactif


class _Serveur:
    def __init__(self, tag="ornith-1.5-9b-mtp-192k"):
        self.current_profile = SimpleNamespace(tag=tag) if tag else None
        self.arrets = 0

    async def stop(self):
        self.arrets += 1
        self.current_profile = None


def _surveillant(ordo, serveur, t):
    return dechargement_inactif.Surveillant(ordo, serveur, delai=600, horloge=lambda: t[0])


def test_un_modele_inactif_au_dela_du_seuil_est_decharge():
    t, ordo, serveur = [0.0], _Ordo(10_000), _Serveur()
    s = _surveillant(ordo, serveur, t)
    assert asyncio.run(s.passe()) is None  # vu chargé à l'instant
    t[0] += 601
    assert asyncio.run(s.passe()) == "ornith-1.5-9b-mtp-192k"
    assert serveur.arrets == 1


def test_un_bail_vivant_empeche_tout_dechargement():
    """Une mission qui réfléchit longtemps tient son bail : elle n'est pas
    inactive, quelle que soit la durée."""
    t, ordo, serveur = [0.0], _Ordo(None), _Serveur()
    s = _surveillant(ordo, serveur, t)
    asyncio.run(s.passe())
    t[0] += 86_400
    assert asyncio.run(s.passe()) is None and serveur.arrets == 0


def test_un_prechargement_sans_bail_n_est_pas_decharge_a_l_instant():
    """`prechauffage.py` charge sans bail : le dernier bail peut dater
    d'une heure, le modèle vient pourtant d'arriver."""
    t, ordo, serveur = [0.0], _Ordo(3_600), _Serveur()
    s = _surveillant(ordo, serveur, t)
    assert asyncio.run(s.passe()) is None
    t[0] += 300
    assert asyncio.run(s.passe()) is None and serveur.arrets == 0


def test_un_bail_arrive_entre_le_constat_et_l_arret_l_emporte():
    t, serveur = [0.0], _Serveur()

    class _OrdoQuiSeRemplit:
        appels = 0

        def llama_server_inactif_depuis_s(self):
            self.appels += 1
            return 10_000 if self.appels <= 2 else None

    s = _surveillant(_OrdoQuiSeRemplit(), serveur, t)
    asyncio.run(s.passe())
    t[0] += 601
    assert asyncio.run(s.passe()) is None and serveur.arrets == 0


def test_le_delai_se_regle_et_zero_desactive(monkeypatch):
    monkeypatch.setenv("HERMES_LLAMACPP_INACTIVITE_S", "0")
    assert dechargement_inactif.delai_s() == 0
    assert dechargement_inactif.demarrer() is None
    monkeypatch.delenv("HERMES_LLAMACPP_INACTIVITE_S")
    assert dechargement_inactif.delai_s() == 600


# ── Le déclencheur : Whisper ne transcrit plus le silence téléversé ──────

@pytest.fixture
def transcription(monkeypatch):
    from fastapi import FastAPI
    from starlette.testclient import TestClient

    from backend.voice import routes as voix

    appels = []

    class _Whisper:
        def is_available(self):
            return True

        def get_name(self):
            return "whisper-factice"

        def transcribe(self, audio, langue="fr"):
            appels.append(audio)
            return "Sous-titres réalisés par la communauté d'Amara.org"

    monkeypatch.setattr(voix, "transcription_partagee", lambda: _Whisper())
    app = FastAPI()
    app.include_router(voix.router)
    return SimpleNamespace(client=TestClient(app), appels=appels, voix=voix)


def _wav_silence(secondes=0.36):
    import io
    import wave

    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * secondes))
    return tampon.getvalue()


def test_un_micro_effleure_ne_devient_pas_un_message(transcription):
    """0,36 s de silence, le cas mesuré : le VAD réel n'y entend rien, et
    Whisper n'est même pas appelé."""
    r = transcription.client.post("/voice/transcribe",
                                  files={"fichier": ("dictee.wav", _wav_silence(), "audio/wav")})
    assert r.status_code == 200
    assert r.json()["texte"] == "" and transcription.appels == []


def test_une_vraie_parole_est_transcrite(transcription, monkeypatch):
    monkeypatch.setattr(transcription.voix, "_parole_ms", lambda chemin: 2338.6)
    r = transcription.client.post("/voice/transcribe",
                                  files={"fichier": ("dictee.wav", _wav_silence(2.5), "audio/wav")})
    assert r.json()["texte"] and len(transcription.appels) == 1
