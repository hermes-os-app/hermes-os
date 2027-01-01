"""Installateur de moteurs vocaux : rien n'est installé hors manifeste, rien
n'est activé sans contrôle, et une empreinte n'est jamais inventée.
"""
from __future__ import annotations

import hashlib
import threading

import pytest
import yaml

from backend.voice import installation as vi


def _manifeste(tmp_path, monkeypatch, *, epingle=False, sha="", installable=True):
    f = {"chemin": "w.bin", "taille": 4, **({"sha256": sha} if sha else {})}
    jeu = {"id": "base", "depot": "x/y", **({"revision": "abc", "fichiers": [f]} if epingle else {"revision": None, "fichiers": []})}
    chemin = tmp_path / "m.yaml"
    chemin.write_text(yaml.safe_dump({"moteurs": {
        "qwen3_tts": {"nom": "Q", "installable": installable, "poids": [jeu]},
        "pocket_tts": {"nom": "P", "installable": False}}}))
    monkeypatch.setattr(vi, "MANIFESTE", chemin)


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    monkeypatch.setattr(vi, "MARGE_DISQUE_OCTETS", 0)
    monkeypatch.setattr(vi, "DISQUE_MIN_SANS_TAILLE", 0)
    return tmp_path


def faux(contenu=b"abcd"):
    def _t(depot, revision, cible, annulation):
        (cible / "w.bin").write_bytes(contenu)
    return _t


def test_un_moteur_non_autorise_ou_inconnu_est_refuse(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch)
    with pytest.raises(vi.InstallationRefusee, match="pas autorisé"):
        vi.installer("pocket_tts", accepter_non_epingle=True, telecharger=faux())
    with pytest.raises(vi.InstallationRefusee, match="inconnu"):
        vi.installer("../../x", telecharger=faux())


def test_non_epingle_exige_un_accord_et_enregistre_les_empreintes_recues(donnees, monkeypatch):
    """Aucune empreinte inventée : sans épinglage, on refuse, puis on
    enregistre le sha256 réellement reçu."""
    _manifeste(donnees, monkeypatch)
    with pytest.raises(vi.InstallationRefusee, match="non épinglées"):
        vi.installer("qwen3_tts", telecharger=faux())
    e = vi.installer("qwen3_tts", accepter_non_epingle=True, telecharger=faux())
    assert e["statut"] == "installe" and e["epingle"] is False
    assert e["empreintes"]["base/w.bin"] == hashlib.sha256(b"abcd").hexdigest()
    assert (vi.dossier_moteur("qwen3_tts") / "poids" / "base" / "w.bin").is_file()


def test_un_sha_incorrect_n_active_rien(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch, epingle=True, sha="0" * 64)
    with pytest.raises(vi.InstallationRefusee, match="sha256 incorrect"):
        vi.installer("qwen3_tts", telecharger=faux())
    d = vi.dossier_moteur("qwen3_tts")
    assert not (d / "poids").exists() and not list(d.glob(".installation-*"))
    assert vi.lire_etat("qwen3_tts")["statut"] == "erreur"


def test_un_sha_correct_active_les_poids(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch, epingle=True, sha=hashlib.sha256(b"abcd").hexdigest())
    assert vi.installer("qwen3_tts", telecharger=faux())["statut"] == "installe"


def test_disque_insuffisant_refuse_avant_de_telecharger(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch)
    monkeypatch.setattr(vi, "DISQUE_MIN_SANS_TAILLE", 10**18)
    appele = []
    with pytest.raises(vi.InstallationRefusee, match="espace disque"):
        vi.installer("qwen3_tts", accepter_non_epingle=True,
                     telecharger=lambda *a: appele.append(1))
    assert not appele


def test_annulation_supprime_le_temporaire_et_garde_l_ancien(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch)
    vi.installer("qwen3_tts", accepter_non_epingle=True, telecharger=faux(b"vieux"))

    def interrompu(depot, revision, cible, annulation):
        (cible / "w.bin").write_bytes(b"nouveau")
        vi.annuler()
    with pytest.raises(vi.InstallationAnnulee):
        vi.installer("qwen3_tts", accepter_non_epingle=True, telecharger=interrompu)
    d = vi.dossier_moteur("qwen3_tts")
    assert (d / "poids" / "base" / "w.bin").read_bytes() == b"vieux"
    assert not list(d.glob(".installation-*")) and vi.lire_etat("qwen3_tts")["statut"] == "annule"


def test_une_seule_installation_a_la_fois(donnees, monkeypatch):
    _manifeste(donnees, monkeypatch)
    pris, libre = threading.Event(), threading.Event()

    def lent(depot, revision, cible, annulation):
        (cible / "w.bin").write_bytes(b"abcd")
        pris.set()
        libre.wait(5)
    t = threading.Thread(target=lambda: vi.installer("qwen3_tts", accepter_non_epingle=True, telecharger=lent))
    t.start()
    assert pris.wait(5)
    with pytest.raises(vi.InstallationRefusee, match="déjà en cours"):
        vi.installer("qwen3_tts", accepter_non_epingle=True, telecharger=faux())
    libre.set()
    t.join(5)
    assert vi.lire_etat("qwen3_tts")["statut"] == "installe"


def test_un_en_cours_orphelin_se_relit_interrompu(donnees, monkeypatch):
    """Redémarrage pendant une installation : l'état persisté dit `en_cours`,
    mais plus aucun processus ne la porte."""
    _manifeste(donnees, monkeypatch)
    vi._ecrire_etat("qwen3_tts", statut="en_cours")
    assert vi.lire_etat("qwen3_tts")["statut"] == "interrompu"


def test_l_environnement_se_lit_sur_le_disque_pas_dans_l_etat_ecrit_a_l_installation(tmp_path, monkeypatch):
    """2026-10-29 : Pocket TTS et Qwen3-TTS parlaient avec leur venv, et l'écran disait « environnement Python : non
    préparé » — la valeur écrite avec les poids n'était jamais relue."""
    from backend.voice import installation

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    manifeste = {"environnement": {"dossier": "venvs/x"}}
    assert installation.environnement_pret(manifeste) == "non_prepare"
    (tmp_path / "venvs" / "x" / "bin").mkdir(parents=True)
    (tmp_path / "venvs" / "x" / "bin" / "python").write_text("")
    assert installation.environnement_pret(manifeste) == "pret"
    assert installation.environnement_pret({}) == "non_prepare"
