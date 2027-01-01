"""Le pont Qwen3-TTS → Pocket TTS : une voix créée devient une voix qui parle.

Demande du 2026-10-28 : « Qwen3-TTS crée les voix, l'autre modèle (Pocket TTS) récupère les voix créées ».
Avant : `profils.rendus` n'était alimenté par personne, `contextes` répondait `profil_applique: false` et aucun
moteur ne lisait un profil.

Ces tests utilisent un faux worker : ils prouvent le pilotage (protocole, rendu noté, repli annoncé, aucun faux
succès), **pas** que Pocket TTS parle sur cette machine — il faut son venv et ses poids.
"""
from __future__ import annotations

import io
import math
import struct
import sys
import textwrap
import wave
from pathlib import Path

import pytest
import yaml

from backend.tests.voix_factice import poser
from backend.voice import installation as vi
from backend.voice import pocket_tts as pt
from backend.voice import profils as vp

PROFIL_FICTIF = "a" * 32


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    return tmp_path


def wav(duree=4.0, amplitude=8000, fs=16000) -> bytes:
    sortie = io.BytesIO()
    with wave.open(sortie, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(fs)
        w.writeframes(b"".join(
            struct.pack("<h", int(amplitude * math.sin(i / 20))) for i in range(int(duree * fs))))
    return sortie.getvalue()


FAUX = """
    import json, sys
    print(json.dumps({"ok": True, "pret": True, "clonage": True}), flush=True)
    for ligne in sys.stdin:
        req = json.loads(ligne)
        if req["operation"] == "quitter":
            break
        if req["operation"] == "exporter":
            %s
        elif req["operation"] == "synthetiser":
            open(req["sortie"], "wb").write(b"RIFF....WAVE")
            print(json.dumps({"ok": True, "sortie": req["sortie"], "duree_s": 1.0}), flush=True)
"""


def faux_worker(tmp_path, exporter: str) -> pt._Worker:
    script = tmp_path / "faux_pocket.py"
    script.write_text(textwrap.dedent(FAUX % exporter.strip()))
    poids = tmp_path / "poids"
    poids.mkdir(exist_ok=True)
    return pt._Worker(interpreteur=Path(sys.executable), script=script, poids=poids)


EXPORT_OK = ('open(req["sortie"], "wb").write(b"empreinte")\n'
             '            print(json.dumps({"ok": True, "sortie": req["sortie"], "temps_s": 0.1}), flush=True)')


@pytest.fixture
def profil():
    p = vp.creer(nom="Voix créée", origine="description", description="voix grave")
    return vp.poser_reference(p["id"], wav(), transcription="Bonjour", origine_moteur="qwen3_tts")


def test_la_reference_de_qwen3tts_devient_une_empreinte_prete(donnees, profil):
    """Le pont : l'audio de référence est le seul objet échangé, le rendu du profil passe `pret`."""
    w = faux_worker(donnees, EXPORT_OK)
    try:
        p = pt.preparer_rendu(profil["id"], worker=w)
    finally:
        w.arreter()
    assert p["rendus"]["pocket_tts"]["statut"] == "pret"
    assert pt.chemin_empreinte(profil["id"]).read_bytes() == b"empreinte"
    assert pt.rendu_pret(profil["id"])


def test_un_echec_de_l_export_est_dit_et_ne_laisse_aucune_empreinte(donnees, profil):
    w = faux_worker(donnees, 'print(json.dumps({"ok": False, "erreur": "poids de clonage absents"}), flush=True)')
    try:
        p = pt.preparer_rendu(profil["id"], worker=w)
    finally:
        w.arreter()
    r = p["rendus"]["pocket_tts"]
    assert r["statut"] == "erreur" and "clonage" in r["detail"]
    assert not pt.rendu_pret(profil["id"])


def test_un_ok_sans_fichier_n_est_pas_un_succes(donnees, profil):
    """Un worker qui annonce `ok` sans avoir écrit l'empreinte ne produit pas une voix « prête »."""
    w = faux_worker(donnees, 'print(json.dumps({"ok": True}), flush=True)')
    try:
        p = pt.preparer_rendu(profil["id"], worker=w)
    finally:
        w.arreter()
    assert p["rendus"]["pocket_tts"]["statut"] == "erreur"
    assert not pt.rendu_pret(profil["id"])


def test_moteur_absent_le_rendu_reste_a_preparer_sans_rien_tenter(profil, monkeypatch):
    monkeypatch.setattr(pt, "python_worker", lambda: Path("/inexistant/python"))
    p = pt.preparer_rendu(profil["id"])
    r = p["rendus"]["pocket_tts"]
    assert r["statut"] == "a_preparer" and "indisponible" in r["detail"]


def test_une_nouvelle_reference_invalide_l_empreinte(donnees, profil):
    w = faux_worker(donnees, EXPORT_OK)
    try:
        pt.preparer_rendu(profil["id"], worker=w)
    finally:
        w.arreter()
    vp.poser_reference(profil["id"], wav(duree=5.0), origine_moteur="qwen3_tts")
    assert not pt.rendu_pret(profil["id"]), "l'ancienne empreinte dérive d'une référence remplacée"


def test_le_fournisseur_ne_parle_que_si_l_empreinte_est_prete(donnees, profil):
    w = faux_worker(donnees, EXPORT_OK)
    voix = pt.PocketTtsLocal(profil["id"], worker=w)
    try:
        assert not voix.is_available()
        with pytest.raises(pt.MoteurIndisponible):
            voix.synthesize("Bonjour")
        pt.preparer_rendu(profil["id"], worker=w)
        assert voix.is_available() and voix.get_name() == f"profil/{profil['id']}"
        assert voix.synthesize("Bonjour").startswith(b"RIFF")
    finally:
        w.arreter()


def test_supprimer_un_profil_emporte_son_dossier_de_rendus(donnees, profil):
    """`supprimer` faisait `unlink` sur chaque entrée : le sous-dossier `rendus/` aurait levé IsADirectoryError."""
    w = faux_worker(donnees, EXPORT_OK)
    try:
        pt.preparer_rendu(profil["id"], worker=w)
    finally:
        w.arreter()
    vp.supprimer(profil["id"])
    with pytest.raises(vp.ProfilIntrouvable):
        vp.lire(profil["id"])


def test_une_voix_de_profil_est_acceptee_et_un_chemin_refuse():
    from backend.voice.preferences import _VOIX_SERVEUR

    assert _VOIX_SERVEUR.match(f"profil/{PROFIL_FICTIF}")
    for mauvais in ("profil/../../x", "profil/" + "A" * 32, "profil/abc", "profil/" + "a" * 33):
        assert not _VOIX_SERVEUR.match(mauvais)


def test_une_voix_de_profil_pas_prete_laisse_la_place_en_le_disant(donnees, profil, monkeypatch):
    """Pas de repli silencieux : `choisir_synthese` annonce pourquoi la voix du profil n'a pas parlé."""
    from backend.voice import moteurs
    from backend.voice.preferences import Preferences

    prefs = Preferences(voix_serveur=f"profil/{profil['id']}")
    monkeypatch.setenv("HERMES_MODELS_DIR", str(donnees / "vide"))
    assert moteurs.choisir_synthese(prefs).fournisseur is None  # aucune voix : rien ne fait semblant de parler
    poser(donnees, monkeypatch)
    choix = moteurs.choisir_synthese(prefs)
    assert choix.voulue == f"profil/{profil['id']}"
    assert choix.fournisseur.get_name() == "pocket/estelle"
    assert choix.repli and "indisponible" in choix.repli


def test_un_contexte_applique_le_profil_seulement_quand_il_peut_parler(donnees, profil, monkeypatch):
    from backend.voice import contextes
    from backend.voice.preferences import Preferences

    contextes.enregistrer({"quotidien": {"voix_serveur": None, "debit": None, "profil_id": profil["id"]}})
    _, info = contextes.appliquer("quotidien", Preferences())
    assert info["profil_applique"] is False and info["profil_cite"] == profil["id"]

    monkeypatch.setattr(pt, "statut", lambda: ("non_verifie", "installé"))
    monkeypatch.setattr(pt, "rendu_pret", lambda _id: True)
    prefs, info = contextes.appliquer("quotidien", Preferences())
    assert info["profil_applique"] is True and prefs.voix_serveur == f"profil/{profil['id']}"


# ── installateur : motifs, jeu optionnel, dépôt « gated » ───────────────────

def _manifeste_pocket(tmp_path, monkeypatch):
    chemin = tmp_path / "m.yaml"
    chemin.write_text(yaml.safe_dump({"moteurs": {"pocket_tts": {
        "nom": "P", "installable": True, "poids": [
            {"id": "synthese", "depot": "k/ouvert", "revision": None, "fichiers": [], "motifs": ["languages/french/*"]},
            {"id": "clonage", "depot": "k/ferme", "revision": None, "fichiers": [], "optionnel": True}]}}}))
    monkeypatch.setattr(vi, "MANIFESTE", chemin)
    monkeypatch.setattr(vi, "MARGE_DISQUE_OCTETS", 0)
    monkeypatch.setattr(vi, "DISQUE_MIN_SANS_TAILLE", 0)


def test_un_depot_a_conditions_d_acces_n_empeche_pas_la_synthese(donnees, monkeypatch):
    """Les poids de clonage (`kyutai/pocket-tts`) exigent d'accepter des conditions sur le site : leur refus ne
    doit pas jeter les poids ouverts déjà reçus, et doit se lire dans le journal."""
    _manifeste_pocket(donnees, monkeypatch)

    def telecharger(depot, revision, cible, annulation):
        if depot == "k/ferme":
            raise vi.InstallationRefusee("k/ferme exige d'accepter ses conditions d'accès")
        (cible / "m.bin").write_bytes(b"ouvert")

    e = vi.installer("pocket_tts", accepter_non_epingle=True, telecharger=telecharger)
    assert e["statut"] == "installe"
    assert any("clonage" in l and "ignoré" in l for l in e["journal"])
    assert (vi.dossier_moteur("pocket_tts") / "poids" / "synthese" / "m.bin").is_file()


def test_un_jeu_non_optionnel_refuse_fait_echouer_l_installation(donnees, monkeypatch):
    _manifeste_pocket(donnees, monkeypatch)

    def telecharger(depot, revision, cible, annulation):
        raise vi.InstallationRefusee("refusé")

    with pytest.raises(vi.InstallationRefusee):
        vi.installer("pocket_tts", accepter_non_epingle=True, telecharger=telecharger)
    assert vi.lire_etat("pocket_tts")["statut"] == "erreur"


def test_les_motifs_du_manifeste_limitent_le_telechargement_reel(donnees, monkeypatch):
    """Sans `allow_patterns`, `kyutai/pocket-tts` ramènerait les sept langues (plusieurs Gio) pour en lire une."""
    _manifeste_pocket(donnees, monkeypatch)
    vus = []

    def faux_snapshot(**kw):
        vus.append((kw["repo_id"], kw.get("allow_patterns")))
        (Path(kw["local_dir"]) / "m.bin").write_bytes(b"x")

    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "snapshot_download", faux_snapshot)
    vi.installer("pocket_tts", accepter_non_epingle=True)
    assert ("k/ouvert", ["languages/french/*"]) in vus
    assert ("k/ferme", None) in vus


def test_le_manifeste_reel_declare_pocket_tts_installable_en_francais_et_en_anglais():
    m = yaml.safe_load(vi.MANIFESTE.read_text(encoding="utf-8"))["moteurs"]["pocket_tts"]
    assert m["installable"] is True
    for jeu in m["poids"]:
        assert jeu["revision"], "révision figée : jamais `main`"
        assert all("french" in motif or "english" in motif for motif in jeu["motifs"]), "deux langues, pas les sept"
    assert [j["id"] for j in m["poids"] if j.get("optionnel")] == ["clonage"]


def test_installer_depuis_un_dossier_telecharge_passe_par_les_memes_controles(donnees, monkeypatch):
    """Réseau de 300 Ko/s le 2026-10-28 : le téléchargement reprenable se fait hors de l'installateur, qui
    contrôle et active ensuite comme pour un téléchargement direct (lien en dur, pas de seconde copie)."""
    import importlib.util

    chemin = donnees / "m.yaml"
    chemin.write_text(yaml.safe_dump({"moteurs": {"qwen3_tts": {"nom": "Q", "installable": True, "poids": [
        {"id": "voice_design", "depot": "x/a", "revision": None, "fichiers": []},
        {"id": "base", "depot": "x/b", "revision": None, "fichiers": []}]}}}))
    monkeypatch.setattr(vi, "MANIFESTE", chemin)
    monkeypatch.setattr(vi, "MARGE_DISQUE_OCTETS", 0)
    monkeypatch.setattr(vi, "DISQUE_MIN_SANS_TAILLE", 0)
    src = donnees / "dl"
    for jeu in ("voice_design", "base"):
        (src / jeu / "speech_tokenizer").mkdir(parents=True)
        (src / jeu / "model.safetensors").write_bytes(jeu.encode())
        (src / jeu / "speech_tokenizer" / "model.safetensors.part").write_bytes(b"inacheve")

    spec = importlib.util.spec_from_file_location(
        "installer_poids_voix", Path(__file__).resolve().parents[2] / "scripts" / "installer_poids_voix.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(sys, "argv", ["x", "qwen3_tts", str(src)])
    assert script.main() == 0

    poids = vi.dossier_moteur("qwen3_tts") / "poids"
    assert (poids / "base" / "model.safetensors").read_bytes() == b"base"
    assert not list(poids.rglob("*.part")), "un fichier inachevé ne s'installe jamais"
    assert vi.lire_etat("qwen3_tts")["statut"] == "installe"


def test_les_workers_voix_sont_lances_en_mode_isole():
    """Premier essai réel de Qwen3-TTS (2026-10-28) : lancé sans `-I`, le worker voyait `backend/voice/` dans
    sys.path ; `locale.py` y masque le module `locale` de la bibliothèque standard et l'import plantait avec
    « No module named 'backend' ». Les deux workers doivent être lancés avec `-I`."""
    from pathlib import Path

    for nom in ("qwen3tts.py", "pocket_tts.py"):
        source = (Path(__file__).resolve().parents[1] / "voice" / nom).read_text(encoding="utf-8")
        assert '"-I"' in source, nom


def test_la_vitesse_change_la_duree_pas_la_hauteur():
    """2026-12-28 : le curseur « Débit » n'agissait que sur Supertonic ; Pocket TTS n'en a pas."""
    import numpy as np

    from backend.voice import vitesse

    f = 24000
    son = (8000 * np.sin(2 * np.pi * 200 * np.arange(2 * f) / f)).astype(np.int16)
    for debit in (0.8, 1.25):
        x = vitesse.etirer(son, f, debit)
        assert abs(len(x) / f - 2 / debit) < 0.01
        assert abs(np.argmax(np.abs(np.fft.rfft(x))) * f / len(x) - 200) < 3
        assert np.abs(x[f // 10:-f // 10].reshape(-1, 1)).max() < 9500  # pas de bosse aux raccords
    assert vitesse.etirer(son, f, 1.0) is son


def test_chaque_langue_a_son_modele_et_une_empreinte_francaise_ne_lit_pas_l_anglais(donnees, profil, monkeypatch):
    from backend.voice import moteurs
    from backend.voice.preferences import Preferences

    for langue in ("fr", "en"):
        poser(donnees, monkeypatch, langue)
    assert pt.langues() == ["fr", "en"] and pt.langue_par_defaut() == "fr"
    estelle = pt.PocketTtsLocal("estelle", famille="pocket")
    assert estelle.voix_pour("fr")[1].name == "estelle.safetensors"
    assert estelle.voix_pour("en")[1].name == "alba.safetensors"
    choix = moteurs.choisir_synthese(Preferences(voix_serveur="pocket/estelle", langue_synthese="en-US").valide())
    assert choix.langue == "en" and "ne parle pas" in choix.repli
    try:
        assert estelle.synthesize("Good morning.", "default", "en")[:4] == b"RIFF"
        assert pt._worker_anglais._proc is not None and pt._worker._proc is None
    finally:
        pt._worker_anglais.arreter()


def test_une_machine_anglaise_parle_anglais_sans_rien_regler(donnees, monkeypatch):
    from backend.voice import moteurs
    from backend.voice.preferences import lire

    poser(donnees, monkeypatch, "en")
    choix = moteurs.choisir_synthese(lire())
    assert (choix.voulue, choix.langue, choix.repli) == ("pocket/alba", "en", None)
