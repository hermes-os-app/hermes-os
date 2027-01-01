"""Préférences vocales : une écriture annoncée est une écriture faite.

Chaque test nomme le défaut de l'audit Voice Center (2026-10-15) qu'il
empêche de revenir.
"""
from __future__ import annotations

import json
import os
import stat
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import ecriture_atomique
from backend.tests.voix_factice import poser
from backend.voice import preferences as vp
from backend.voice import routes as vr


@pytest.fixture
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def client(donnees):
    app = FastAPI()
    app.include_router(vr.router)
    return TestClient(app)


def _fichier(donnees):
    return donnees / vp.DOSSIER / vp.FICHIER


# -- écriture atomique ---------------------------------------------------

def test_une_ecriture_qui_echoue_laisse_le_dernier_etat_valide(donnees, monkeypatch) -> None:
    """Avant : `write_text` tronquait le fichier puis échouait, et la lecture
    suivante rendait les défauts sans rien dire."""
    vp.ecrire(vp.Preferences(debit=1.5))

    def casse(*a, **k):
        raise OSError("disque plein")

    monkeypatch.setattr(ecriture_atomique.os, "replace", casse)
    with pytest.raises(vp.EcritureImpossible):
        vp.ecrire(vp.Preferences(debit=0.7))

    assert vp.lire().debit == 1.5
    assert not [f for f in os.listdir(_fichier(donnees).parent) if f.endswith(".tmp")]


def test_le_fichier_est_prive(donnees) -> None:
    vp.ecrire(vp.Preferences())
    assert stat.S_IMODE(os.stat(_fichier(donnees)).st_mode) == 0o600


def test_un_fichier_tronque_rend_les_defauts_et_le_dit(donnees, caplog) -> None:
    _fichier(donnees).parent.mkdir(parents=True)
    _fichier(donnees).write_text('{"debit": 1.', encoding="utf-8")
    with caplog.at_level("WARNING", logger="hermes_os.voice"):
        assert vp.lire().debit == 1.0
    assert "illisibles" in caplog.text


def test_une_valeur_non_numerique_ne_fait_pas_tomber_la_lecture(donnees) -> None:
    """Avant : `float("vite")` levait hors du `try` — /state répondait 422/500."""
    _fichier(donnees).parent.mkdir(parents=True)
    _fichier(donnees).write_text('{"debit": "vite", "hauteur": null}', encoding="utf-8")
    p = vp.lire()
    assert (p.debit, p.hauteur) == (1.0, 1.0)


# -- migration -----------------------------------------------------------

def test_l_ancienne_langue_devient_les_deux_langues(donnees) -> None:
    _fichier(donnees).parent.mkdir(parents=True)
    _fichier(donnees).write_text('{"langue": "en-GB"}', encoding="utf-8")
    p = vp.lire()
    assert (p.langue_dictee, p.langue_synthese) == ("en-GB", "en-GB")


@pytest.mark.parametrize("anciens,mode", [
    ({"silencieux": True, "mains_libres": True}, "silencieux"),
    ({"mains_libres": True}, "mains_libres"),
    ({"lecture_automatique": True}, "reponses"),
    # Les trois faux : l'écran présentait ce cas comme « Réponses » — c'est le
    # fichier réel de l'opérateur (2026-10-15). Le migrer vers « silencieux »
    # aurait coupé la voix de ses tours dictés.
    ({"lecture_automatique": False, "mains_libres": False, "silencieux": False}, "reponses"),
    ({}, "reponses"),
])
def test_les_trois_booleens_deviennent_un_mode(donnees, anciens, mode) -> None:
    _fichier(donnees).parent.mkdir(parents=True)
    _fichier(donnees).write_text(json.dumps(anciens), encoding="utf-8")
    assert vp.lire().mode_vocal == mode


def test_la_lecture_des_tours_ecrits_suit_l_ancienne_lecture_automatique(donnees) -> None:
    _fichier(donnees).parent.mkdir(parents=True)
    _fichier(donnees).write_text('{"lecture_automatique": true}', encoding="utf-8")
    assert vp.lire().lire_tours_ecrits is True
    _fichier(donnees).write_text('{"lecture_automatique": false}', encoding="utf-8")
    assert vp.lire().lire_tours_ecrits is False


def test_l_ancien_fichier_est_lu_sans_etre_efface(tmp_path, monkeypatch) -> None:
    """`voix.json` vivait dans `$HERMES_DATA_DIR` (ou `~/.hermes_os`) : il est
    relu, jamais supprimé, et le premier enregistrement le rejoint dans `voix/`."""
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    (tmp_path / vp.FICHIER_ANCIEN).write_text(
        '{"voix_serveur": "pocket/alba", "debit": 0.9}', encoding="utf-8")
    assert vp.lire().voix_serveur == "pocket/alba"
    vp.ecrire(vp.lire())
    assert (tmp_path / vp.DOSSIER / vp.FICHIER).is_file()
    assert (tmp_path / vp.FICHIER_ANCIEN).is_file()


# -- validation ----------------------------------------------------------

@pytest.mark.parametrize("voix", [
    "pocket/../../x", "pocket/", "pocket/a/b", "kokoro/x", "pocket/..", "pocket/ x", "piper/a", "supertonic/M1",
])
def test_un_nom_de_voix_qui_sort_du_dossier_est_refuse(voix) -> None:
    """Avant : seule la famille était vérifiée — `famille/../../x` construisait
    `dossier/../../x.onnx`."""
    assert vp.Preferences(voix_serveur=voix).valide().voix_serveur == "pocket/estelle"


def test_une_langue_qui_n_en_est_pas_une_retombe_sur_le_francais() -> None:
    p = vp.Preferences(langue_dictee="n'importe quoi; rm", langue_synthese="12").valide()
    assert (p.langue_dictee, p.langue_synthese) == ("fr-FR", "fr-FR")


def test_un_mode_inconnu_retombe_sur_silencieux() -> None:
    assert vp.Preferences(mode_vocal="hurlant").valide().mode_vocal == "silencieux"


# -- route : fusion, révision, erreurs ------------------------------------

def test_le_put_ne_change_que_les_champs_envoyes(client) -> None:
    """Avant : un champ omis revenait à sa valeur par défaut — un client dont
    `state()` avait échoué écrasait tous les réglages du serveur."""
    client.put("/voice/preferences", json={"debit": 1.4, "voix_serveur": "pocket/alba"})
    r = client.put("/voice/preferences", json={"mode_vocal": "reponses"})
    p = r.json()["preferences"]
    assert (p["debit"], p["voix_serveur"], p["mode_vocal"]) == (1.4, "pocket/alba", "reponses")


def test_un_client_d_avant_la_refonte_reste_servi(client) -> None:
    p = client.put("/voice/preferences", json={"langue": "de-DE", "mains_libres": True}).json()["preferences"]
    assert (p["langue_dictee"], p["langue_synthese"], p["mode_vocal"]) == ("de-DE", "de-DE", "mains_libres")


def test_une_revision_perimee_est_refusee_sans_ecraser(client) -> None:
    premiere = client.put("/voice/preferences", json={"debit": 1.2}).json()["preferences"]["revision"]
    client.put("/voice/preferences", json={"debit": 1.8})
    r = client.put("/voice/preferences", json={"debit": 0.6, "revision_attendue": premiere})
    assert r.status_code == 409
    assert r.json()["detail"]["revision"] == premiere + 1
    assert vp.lire().debit == 1.8


def test_la_revision_courante_est_acceptee(client) -> None:
    rev = client.put("/voice/preferences", json={"debit": 1.2}).json()["preferences"]["revision"]
    assert client.put("/voice/preferences", json={"debit": 1.3, "revision_attendue": rev}).status_code == 200


def test_une_ecriture_impossible_repond_500_sans_chemin(client, donnees, monkeypatch) -> None:
    """Avant : 200 avec les valeurs, comme si tout était enregistré."""
    monkeypatch.setattr(ecriture_atomique.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError(f"{donnees}")))
    r = client.put("/voice/preferences", json={"debit": 1.2})
    assert r.status_code == 500
    assert str(donnees) not in r.text


@pytest.mark.parametrize("corps", [[1, 2], "texte", 3])
def test_un_corps_qui_n_est_pas_un_objet_est_un_422(client, corps) -> None:
    """Avant : `.items()` sur une liste — un 500."""
    assert client.put("/voice/preferences", json=corps).status_code == 422


def test_deux_put_concurrents_ne_perdent_aucun_champ(client) -> None:
    def envoyer(champ, valeur):
        client.put("/voice/preferences", json={champ: valeur})

    fils = [threading.Thread(target=envoyer, args=("debit", 1.7)),
            threading.Thread(target=envoyer, args=("hauteur", 0.8)),
            threading.Thread(target=envoyer, args=("moteur", "navigateur"))]
    [f.start() for f in fils]
    [f.join() for f in fils]
    p = vp.lire()
    assert (p.debit, p.hauteur, p.moteur) == (1.7, 0.8, "navigateur")
    assert p.revision == 3


# -- /speak et /transcribe -----------------------------------------------

def test_speak_refuse_un_texte_trop_long(client) -> None:
    r = client.post("/voice/speak", json={"texte": "a" * (vr.TEXTE_MAX + 1)})
    assert r.status_code == 413


def test_transcribe_refuse_un_audio_trop_volumineux(client, monkeypatch) -> None:
    monkeypatch.setattr(vr, "AUDIO_MAX_OCTETS", 1024)
    r = client.post("/voice/transcribe", files={"fichier": ("a.wav", b"x" * 4096)})
    assert r.status_code in (413, 503)  # 503 si Whisper est absent de la machine


# -- moteurs : disponibilité honnête, entrées hostiles ---------------------

def test_une_erreur_whisper_sur_l_ecoute_est_dite_au_client(donnees, monkeypatch, client) -> None:
    """Avant : le client avait reçu `fin_parole` puis attendait pour toujours."""
    import numpy as np

    class FauxWhisper:
        def is_available(self): return True
        def _modele(self): return None
        def transcribe(self, *a, **k): raise RuntimeError("modèle cassé")

    monkeypatch.setattr(vr, "transcription_partagee", lambda: FauxWhisper())
    import backend.voice.ecoute as ec

    class FausseSession:
        mode = "mains_libres"
        niveau = (0, 0, 0)
        ecoute_ouverte = False
        parole_entendue = False
        def pousser(self, octets):
            return [{"type": "fin_parole", "tronque": False, "enonce": [np.zeros(16000, dtype=np.float32)]}]
        def enonce_courant(self): return np.zeros(0, dtype=np.float32)

    monkeypatch.setattr(ec, "vad_disponible", lambda: True)
    monkeypatch.setattr(ec, "eveil_disponible", lambda: False)
    monkeypatch.setattr(ec, "Ecoute", lambda *a, **k: FausseSession())
    with client.websocket_connect("/voice/ecoute") as ws:
        assert ws.receive_json()["type"] == "pret"
        ws.send_bytes(b"\0" * 1024)
        types = [ws.receive_json()["type"] for _ in range(2)]
    assert types == ["fin_parole", "erreur"]


# -- contrat des moteurs ---------------------------------------------------

def test_les_capacites_disent_ce_que_le_moteur_applique() -> None:
    """Avant : débit et hauteur étaient toujours proposés ; aucun moteur n'applique la hauteur."""
    from backend.voice.moteurs import etats_synthese

    par_id = {e.id: e for e in etats_synthese()}
    assert set(par_id) == {"pocket_tts"}
    assert par_id["pocket_tts"].capacites.debit is True and not par_id["pocket_tts"].capacites.hauteur


def test_un_moteur_sans_modele_est_dependance_manquante(tmp_path, monkeypatch) -> None:
    from backend.voice.moteurs import etats_synthese

    monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path))
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    par_id = {e.id: e for e in etats_synthese()}
    assert par_id["pocket_tts"].statut == "dependance_manquante"


def test_une_langue_non_prise_en_charge_est_annoncee_en_repli(tmp_path, monkeypatch) -> None:
    poser(tmp_path, monkeypatch)
    from backend.voice.moteurs import choisir_synthese

    choix = choisir_synthese(vp.Preferences(langue_synthese="zz", voix_serveur="pocket/alba").valide())
    assert choix.langue == "fr"
    assert "zz" in choix.langue_repli


def test_la_voix_de_repli_est_nommee_avec_sa_raison(tmp_path, monkeypatch) -> None:
    poser(tmp_path, monkeypatch)
    from backend.voice.moteurs import choisir_synthese

    choix = choisir_synthese(vp.Preferences(voix_serveur="pocket/absente").valide())
    assert choix.fournisseur.get_name() == "pocket/estelle"
    assert "pocket/absente" in choix.repli


def test_speak_annonce_la_voix_la_langue_et_le_repli(client, donnees, tmp_path, monkeypatch) -> None:
    poser(tmp_path, monkeypatch)
    client.put("/voice/preferences", json={"voix_serveur": "pocket/absente", "langue_synthese": "fr-FR"})
    r = client.post("/voice/speak", json={"texte": "Bonjour."})
    assert r.status_code == 200 and r.content[:4] == b"RIFF"
    assert r.headers["x-hermes-voix"] == "pocket/estelle"
    assert r.headers["x-hermes-langue"] == "fr"
    assert "pocket/absente" in r.headers["x-hermes-repli"]


def test_le_rapport_porte_les_moteurs_et_plus_de_navigateur(donnees) -> None:
    r = vp.rapport()
    assert {m["id"] for m in r["moteurs"]} == {"pocket_tts"}
    assert all(c["ou"] == "serveur" for c in r["capacites"])
