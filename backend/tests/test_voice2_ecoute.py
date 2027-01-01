"""Voice 2.0 — l'écoute continue, le flux du HUD, la voix du serveur
(2026-09-27).

Chaque test nomme ce qu'il empêche. Les deux défauts trouvés en mesurant
sur les vrais modèles y figurent : le sous-titre provisoire transcrit avant
que le VAD n'entende une voix (« Sous-titres réalisés par la communauté
d'Amara.org »), et le mot d'éveil fantôme à 0,998 sur une fenêtre encore
pleine de zéros.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from backend.voice import ecoute as E
from backend.voice.ecoute import Ecoute, Segmenteur, _trames


TRAME = np.zeros(E.TRAME, dtype=np.float32)


def _pousser(seg: Segmenteur, probas: list[float]) -> list[dict]:
    evts: list[dict] = []
    for p in probas:
        evts.extend(seg.pousser(TRAME, p))
    return evts


class _FauxVAD:
    """Une probabilité par trame, rejouée dans l'ordre."""

    def __init__(self, probas: list[float]) -> None:
        self._probas = list(probas)

    def probabilite(self, trame) -> float:
        return self._probas.pop(0) if self._probas else 0.0


def _pcm(trames: int, amplitude: float = 0.0) -> bytes:
    x = np.full(trames * E.TRAME, amplitude, dtype=np.float32)
    return (x * 32767).astype("<i2").tobytes()


# -- le segmenteur -------------------------------------------------------

class TestSegmenteur:
    def test_une_toux_n_ouvre_pas_d_enonce(self):
        """Plus court que PAROLE_MIN_MS : ni énoncé ni interruption."""
        seg = Segmenteur()
        evts = _pousser(seg, [0.9] * (_trames(E.PAROLE_MIN_MS) - 1) + [0.0] * 5)
        assert evts == []
        assert not seg.en_parole

    def test_la_parole_ouvre_un_enonce_apres_250_ms(self):
        seg = Segmenteur()
        evts = _pousser(seg, [0.9] * _trames(E.PAROLE_MIN_MS))
        assert evts == [{"type": "debut_parole"}]
        assert seg.en_parole

    def test_une_pause_entre_phrases_ne_coupe_pas_l_operateur(self):
        """Mesuré : les pauses entre phrases durent ~350 ms. Une fin
        d'énoncé plus courte que 800 ms couperait à chaque virgule."""
        seg = Segmenteur()
        _pousser(seg, [0.9] * 10)
        evts = _pousser(seg, [0.1] * _trames(350) + [0.9] * 5)
        assert evts == []
        assert seg.en_parole

    def test_800_ms_de_silence_ferment_l_enonce(self):
        seg = Segmenteur()
        _pousser(seg, [0.9] * 20)
        evts = _pousser(seg, [0.1] * _trames(E.SILENCE_FIN_MS))
        assert [e["type"] for e in evts] == ["fin_parole"]
        assert not seg.en_parole

    def test_la_premiere_syllabe_est_gardee(self):
        """Le VAD confirme la parole après qu'elle a commencé : sans le
        pré-roulement, Whisper recevrait une phrase amputée."""
        seg = Segmenteur()
        _pousser(seg, [0.0] * 30)
        _pousser(seg, [0.9] * 20)
        fin = _pousser(seg, [0.1] * _trames(E.SILENCE_FIN_MS))[0]
        # pré-roulement (dont les trames de confirmation) + parole + ~200 ms
        assert len(fin["enonce"]) >= 20 + _trames(E.PRE_ROLL_MS) - _trames(E.PAROLE_MIN_MS)
        # le silence final est rogné, pas envoyé en entier à Whisper
        assert len(fin["enonce"]) < 20 + _trames(E.PRE_ROLL_MS) + _trames(E.SILENCE_FIN_MS)

    def test_un_enonce_sans_fin_est_borne(self):
        seg = Segmenteur()
        evts = _pousser(seg, [0.9] * (E.ENONCE_MAX_S * 1000 // E.MS_PAR_TRAME + 20))
        fins = [e for e in evts if e["type"] == "fin_parole"]
        assert fins and fins[0]["tronque"] is True


# -- l'écoute ------------------------------------------------------------

class TestEcoute:
    def test_un_appui_sans_parole_n_atteint_pas_whisper(self):
        """Whisper à qui l'on donne du silence invente une phrase."""
        e = Ecoute("appui", vad=_FauxVAD([0.01] * 40))
        e.appuyer()
        e.pousser(_pcm(40))
        assert e.relacher() == [{"type": "rien", "raison": "aucune parole détectée"}]

    def test_un_appui_avec_parole_rend_tout_ce_qui_a_ete_tenu(self):
        e = Ecoute("appui", vad=_FauxVAD([0.01] * 5 + [0.9] * 20 + [0.01] * 5))
        e.appuyer()
        e.pousser(_pcm(30))
        (fin,) = e.relacher()
        assert fin["type"] == "fin_parole"
        assert len(fin["enonce"]) == 30

    def test_pas_de_sous_titre_avant_qu_une_voix_soit_entendue(self):
        """Incident du 2026-09-27 : en appui, un provisoire lancé sur 0,3 s
        de silence est revenu « Sous-titres réalisés par la communauté
        d'Amara.org ». Le provisoire attend que le VAD ait entendu 250 ms
        de voix."""
        e = Ecoute("appui", vad=_FauxVAD([0.01] * 20 + [0.9] * 20))
        e.appuyer()
        e.pousser(_pcm(20))
        assert not e.parole_entendue
        e.pousser(_pcm(20))
        assert e.parole_entendue

    def test_les_niveaux_sont_ceux_des_trames_recues(self):
        """Le HUD n'affiche rien de simulé : crête et énergie de la trame."""
        e = Ecoute("mains_libres", vad=_FauxVAD([0.9]))
        e.pousser(_pcm(1, amplitude=0.25))
        peak, rms, vad = e.niveau
        assert peak == pytest.approx(0.25, abs=1e-3)
        assert rms == pytest.approx(0.25, abs=1e-3)
        assert vad is True

    def test_en_mode_appui_la_reprise_de_parole_reste_detectee(self):
        """Micro ouvert sans bouton tenu : l'opérateur doit pouvoir faire
        taire Hermes en parlant, sans chercher le bouton."""
        e = Ecoute("appui", vad=_FauxVAD([0.9] * 10))
        evts = e.pousser(_pcm(10))
        assert {"type": "debut_parole"} in evts
        assert not any(x["type"] == "fin_parole" for x in evts)

    def test_en_attente_du_mot_d_eveil_rien_n_est_ecoute(self):
        class _Eveil:
            def __init__(self):
                self.scores = [0.0] * 5 + [0.97]

            def pousser(self, _):
                return self.scores.pop(0) if self.scores else 0.0

            def reinitialiser(self):
                pass

        e = Ecoute("eveil", vad=_FauxVAD([0.9] * 40), eveil=_Eveil())
        evts = e.pousser(_pcm(5))
        assert evts == []
        assert not e.ecoute_ouverte  # le HUD reste caché
        evts = e.pousser(_pcm(1))
        assert evts == [{"type": "eveil", "score": 0.97}]
        assert e.ecoute_ouverte
        evts = e.pousser(_pcm(_trames(E.PAROLE_MIN_MS)))
        assert {"type": "debut_parole"} in evts


class TestMotDEveil:
    def test_aucun_score_tant_que_la_fenetre_n_est_pas_pleine(self, monkeypatch):
        """Incident du 2026-09-27 : fenêtre d'embeddings initialisée à zéro,
        le classifieur a rendu 0,998 sur une phrase française au démarrage.
        Aucun score avant 16 embeddings réels."""

        class _Session:
            def __init__(self, sortie):
                self._sortie = sortie

            def run(self, _noms, _entrees):
                return [self._sortie]

        monkeypatch.setattr(E.DetecteurDEveil, "_sessions", (
            _Session(np.zeros((1, 1, 8, 32), dtype=np.float32)),
            _Session(np.zeros((1, 1, 1, 96), dtype=np.float32)),
            _Session(np.array([[1.0]], dtype=np.float32)),  # toujours « éveillé »
        ))
        d = E.DetecteurDEveil()
        bloc = np.zeros(E.DetecteurDEveil.BLOC, dtype=np.float32)
        # le premier bloc remplit le tampon mel (1280 + 480), puis 15
        # embeddings ne suffisent pas
        scores = [d.pousser(bloc) for _ in range(17)]
        assert max(scores[:16]) == 0.0
        assert scores[16] == 1.0
        d.reinitialiser()
        assert d.pousser(bloc) == 0.0


# -- le flux du HUD --------------------------------------------------------

class TestFluxHud:
    def test_publie_l_etat_au_vocabulaire_de_voxtype(self, tmp_path):
        from backend.voice.hud import FluxHud

        f = tmp_path / "hermes-os" / "voice-hud.json"
        FluxHud(f).publier("recording", peak=0.3, rms=0.1, vad=True)
        d = json.loads(f.read_text())
        assert d["source"] == "hermes-os"
        assert d["state"] == "recording"
        assert d["peak"] == 0.3 and d["vad"] == 1
        assert isinstance(d["ts_ms"], int)

    def test_fermer_cache_le_hud_tout_de_suite(self, tmp_path):
        from backend.voice.hud import FluxHud

        f = tmp_path / "voice-hud.json"
        h = FluxHud(f)
        h.publier("recording", peak=0.5)
        h.fermer()
        assert json.loads(f.read_text())["state"] == "idle"

    def test_un_changement_d_etat_n_attend_pas_la_cadence(self, tmp_path):
        from backend.voice.hud import FluxHud

        f = tmp_path / "voice-hud.json"
        h = FluxHud(f)
        h.publier("recording")
        h.publier("transcribing")
        assert json.loads(f.read_text())["state"] == "transcribing"

    def test_les_niveaux_sont_bornes_a_20_ecritures_par_seconde(self, tmp_path):
        from backend.voice.hud import FluxHud

        f = tmp_path / "voice-hud.json"
        h = FluxHud(f)
        h.publier("recording", peak=0.1)
        h.publier("recording", peak=0.9)
        assert json.loads(f.read_text())["peak"] == 0.1

    def test_sans_session_graphique_rien_n_est_ecrit(self, monkeypatch):
        from backend.voice.hud import chemin_du_flux

        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        assert chemin_du_flux() is None
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/tmp")
        monkeypatch.setenv("HERMES_VOICE_HUD", "0")
        assert chemin_du_flux() is None

    def test_un_hud_injoignable_ne_coupe_jamais_la_voix(self, tmp_path):
        from backend.voice.hud import FluxHud

        bloque = tmp_path / "fichier"
        bloque.write_text("x")
        h = FluxHud(bloque / "sous" / "voice-hud.json")
        h.publier("recording")  # ne lève pas
        h.publier("idle")


# -- la route --------------------------------------------------------------

class TestRouteEcoute:
    @pytest.fixture
    def client(self, monkeypatch, tmp_path):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from backend.voice import routes

        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        monkeypatch.setattr(E, "vad_disponible", lambda: True)
        monkeypatch.setattr(E, "eveil_disponible", lambda: False)
        monkeypatch.setattr(E, "DetecteurDeParole", lambda: _FauxVAD([0.01] * 1000))

        class _Whisper:
            def is_available(self):
                return True

            def _modele(self):
                return None

            def transcribe(self, audio, langue):
                raise AssertionError("Whisper ne doit pas être appelé sur du silence")

        monkeypatch.setattr(routes, "transcription_partagee", lambda: _Whisper())
        app = FastAPI()
        app.include_router(routes.router)
        return TestClient(app), tmp_path / "hermes-os" / "voice-hud.json"

    def test_un_appui_silencieux_rend_rien_et_le_hud_se_ferme(self, client):
        c, hud = client
        with c.websocket_connect("/voice/ecoute?mode=appui") as ws:
            assert ws.receive_json()["type"] == "pret"
            ws.send_text(json.dumps({"type": "appui"}))
            ws.send_bytes(_pcm(20))
            ws.send_text(json.dumps({"type": "relache"}))
            assert ws.receive_json() == {"type": "rien", "raison": "aucune parole détectée"}
            assert json.loads(hud.read_text())["state"] == "recording"
        assert json.loads(hud.read_text())["state"] == "idle"

    def test_eveil_sans_modele_retombe_sur_les_mains_libres(self, client):
        c, _ = client
        with c.websocket_connect("/voice/ecoute?mode=eveil") as ws:
            assert ws.receive_json()["mode"] == "mains_libres"


# -- la voix du serveur ----------------------------------------------------

class TestVoixDuServeur:
    def test_sans_aucune_voix_rien_ne_se_dit_disponible(self, monkeypatch, tmp_path):
        from backend.voice import locale

        monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path))
        monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
        voix = locale.synthese_choisie()
        assert voix.get_name() == "pocket/estelle" and not voix.is_available()

    def test_la_voix_serveur_inconnue_est_ramenee_au_defaut(self):
        from backend.voice.preferences import Preferences

        assert Preferences(voix_serveur="kokoro/x").valide().voix_serveur == "pocket/estelle"
        # Un réglage d'avant le retrait de Piper et de Supertonic (2026-12-28) est ramené, il ne reste pas muet.
        for ancienne in ("piper/fr_FR-siwis-medium", "supertonic/M3"):
            assert Preferences(voix_serveur=ancienne).valide().voix_serveur == "pocket/estelle"


def test_la_parole_se_confirme_apres_le_debut_d_enonce():
    """Le début d'un énoncé tient à 250 ms : une toux y arrive. Couper Jarvis attend davantage de voix."""
    seg = Segmenteur(confirmation_trames=_trames(500))
    evts = _pousser(seg, [0.9] * _trames(400))
    assert {"type": "debut_parole"} in evts and {"type": "parole_confirmee"} not in evts
    assert _pousser(seg, [0.9] * _trames(200)) == [{"type": "parole_confirmee"}]
    assert _pousser(seg, [0.9] * _trames(200)) == []


def test_sans_reglage_aucune_confirmation_n_est_emise():
    assert {"type": "parole_confirmee"} not in _pousser(Segmenteur(), [0.9] * 40)


def test_la_pause_annonce_l_enonce_et_la_fin_dit_si_elle_valait():
    """La transcription part à la pause : elle ne sert que si aucune parole n'a repris depuis."""
    seg = Segmenteur(pause_trames=_trames(200), silence_fin_trames=_trames(550))
    _pousser(seg, [0.9] * 20)
    evts = _pousser(seg, [0.0] * _trames(550))
    assert [e["type"] for e in evts] == ["pause_parole", "fin_parole"] and evts[1]["apres_pause"] is True

    seg = Segmenteur(pause_trames=_trames(200), silence_fin_trames=_trames(550))
    _pousser(seg, [0.9] * 20)
    _pousser(seg, [0.0] * _trames(300))
    _pousser(seg, [0.9] * 5)
    evts = _pousser(seg, [0.0] * _trames(150))
    assert not [e for e in evts if e["type"] == "fin_parole"]
