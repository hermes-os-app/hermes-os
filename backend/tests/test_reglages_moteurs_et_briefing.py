"""Réglages par moteur, voix du briefing et « Hermesse » (2026-10-28).

Incidents que ces tests empêchent :
- Pocket TTS lisait « Hermes » en avalant le « s » final (« Herm ») : l'opérateur a validé « Hermesse » à l'oreille.
- Le briefing parlait avec la voix du chat quelle que soit la voix choisie pour lui : le contexte
  « briefing » existait mais rien ne l'appelait.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.voice import prononciation, reglages_moteurs as rm
from backend.voice import routes as vr


@pytest.fixture
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("backend.voice.pocket_tts.arreter", lambda: None)
    return tmp_path


@pytest.fixture
def client(donnees):
    app = FastAPI()
    app.include_router(vr.router)
    return TestClient(app)


def test_sans_rien_enregistre_les_valeurs_sont_les_defauts_de_la_bibliotheque(donnees):
    assert rm.lire("pocket_tts") == {"temperature": 0.3, "seuil_fin": -4.0, "pas_echantillonneur": 1}


def test_un_reglage_hors_bornes_est_refuse_pas_tronque(donnees):
    with pytest.raises(rm.ReglageInvalide):
        rm.enregistrer("pocket_tts", {"temperature": 9})
    with pytest.raises(rm.ReglageInvalide):
        rm.enregistrer("pocket_tts", {"pas_echantillonneur": 1.5})
    with pytest.raises(rm.ReglageInvalide):
        rm.enregistrer("pocket_tts", {"inexistant": 1})
    assert rm.lire("pocket_tts")["temperature"] == 0.3


def test_un_reglage_enregistre_survit_et_se_reinitialise(donnees):
    rm.enregistrer("pocket_tts", {"pas_echantillonneur": 4})
    assert rm.valeur("pocket_tts", "pas_echantillonneur") == 4 and rm.valeur("pocket_tts", "temperature") == 0.3
    rm.reinitialiser("pocket_tts")
    assert rm.valeur("pocket_tts", "pas_echantillonneur") == 1


def test_pocket_redemarre_pour_prendre_ses_nouveaux_reglages(donnees, monkeypatch):
    arrets: list[int] = []
    monkeypatch.setattr("backend.voice.pocket_tts.arreter", lambda: arrets.append(1))
    rm.enregistrer("pocket_tts", {"temperature": 0.5})
    assert arrets == [1]


def test_les_reglages_de_pocket_arrivent_au_worker(donnees):
    from backend.voice import pocket_tts

    rm.enregistrer("pocket_tts", {"temperature": 0.6, "seuil_fin": -3.0, "pas_echantillonneur": 2})
    assert pocket_tts._options_echantillonnage() == {
        "HERMES_POCKET_TEMP": "0.6", "HERMES_POCKET_EOS": "-3.0", "HERMES_POCKET_PAS": "2"}


def test_les_routes_exposent_le_schema_et_refusent_une_valeur_fausse(client):
    r = client.get("/voice/reglages-moteurs").json()
    assert {s["cle"] for s in r["schema"]["pocket_tts"]} == {"temperature", "seuil_fin", "pas_echantillonneur"}
    assert client.put("/voice/reglages-moteurs/pocket_tts", json={"valeurs": {"temperature": 0.4}}).json()["valeurs"]["temperature"] == 0.4
    assert client.put("/voice/reglages-moteurs/pocket_tts", json={"valeurs": {"temperature": 99}}).status_code == 422
    assert client.put("/voice/reglages-moteurs/inconnu", json={"valeurs": {"a": 1}}).status_code == 422


def test_hermes_se_lit_hermesse_pour_tous_les_moteurs():
    regles = prononciation.valider([{"langue": "*", "motif": "Hermes", "remplacement": "Hermesse", "mot_entier": True}])
    assert prononciation.appliquer("Ici Hermes, et hermes.", "fr", regles) == "Ici Hermesse, et Hermesse."
    assert prononciation.appliquer("Hermes", "en", regles) == "Hermesse"
    assert prononciation.appliquer("Hermesse", "fr", regles) == "Hermesse"  # pas de double « sse »


def test_le_briefing_parle_avec_la_voix_de_son_contexte_et_le_dictionnaire(donnees, monkeypatch, tmp_path):
    from backend.services import briefing

    dits: list[tuple[str, str]] = []
    voix = SimpleNamespace(is_available=lambda: True, get_name=lambda: "profil/x",
                           synthesize=lambda t, v, langue: dits.append((t, langue)) or b"RIFF" + b"\0" * 100)
    demandes: list[str] = []

    def contexte(nom, prefs):
        demandes.append(nom)
        return prefs, {"contexte": nom}

    monkeypatch.setattr("backend.voice.contextes.appliquer", contexte)
    monkeypatch.setattr("backend.voice.moteurs.choisir_synthese",
                        lambda p: SimpleNamespace(fournisseur=voix, langue="fr", contexte=None))
    monkeypatch.setattr("backend.voice.locale.partager", lambda f: f)
    prononciation.enregistrer([{"langue": "*", "motif": "Hermes", "remplacement": "Hermesse", "mot_entier": True}])
    monkeypatch.setattr(briefing, "_dossier", lambda: tmp_path)
    monkeypatch.setattr(briefing, "_notifier", lambda t: False)
    monkeypatch.setattr("backend.runtime.ticker_routines.derniere_sortie", lambda j: tmp_path / "s.md")
    monkeypatch.setattr("backend.runtime.ticker_routines.reponse_de", lambda s: "Bonjour, ici Hermes.")
    monkeypatch.setattr("backend.services.telegram.envoyer", lambda t, w, **k: {"envoye": False})
    monkeypatch.setattr("backend.services.routines_agent._tracer", lambda *a, **k: None)

    fiche = asyncio.run(briefing.preparer("j1"))

    assert demandes == ["briefing"]
    assert dits == [("Bonjour, ici Hermesse.", "fr")]
    assert fiche["voix"] == "profil/x" and fiche["texte"] == "Bonjour, ici Hermes."  # le texte gardé reste l'original
