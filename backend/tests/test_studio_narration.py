"""La voix off du Studio : Drama 3 lit, Whisper choisit (2026-12-17).

Les moteurs du chat (Supertonic, Piper), Qwen3-TTS et ZONOS3 ont quitté le Studio : Camille n'a gardé que Drama 3 à
l'écoute. Le moteur est factice ici ; sa commande et son refus de carte sont dans `test_studio_drama3.py`.
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest

from backend.studio import narration
from backend.studio.narration import Narration, VoixIndisponible, synthetiser


@pytest.fixture(autouse=True)
def voix(tmp_path_factory, monkeypatch):
    racine = tmp_path_factory.mktemp("drama")
    for nom, langue in (("chaine", "fr"), ("rupert", "en")):
        (racine / nom).mkdir()
        (racine / nom / "reference.wav").write_bytes(b"RIFF")
        (racine / nom / "reference.txt").write_text("Bonjour.")
        (racine / nom / "voix.json").write_text(json.dumps({"nom": nom, "langue": langue}))
    monkeypatch.setenv("HERMES_STUDIO_VOIX_DRAMA", str(racine))
    return racine


class Moteur:
    """Écrit une demi-seconde par prise et retient ce qu'on lui a demandé."""

    def __init__(self, *, muet_sur=()):
        self.muet_sur, self.lignes = muet_sur, []

    def __call__(self, lignes):
        self.lignes += lignes
        faites = []
        for l in lignes:
            if any(m in l["texte"] for m in self.muet_sur):
                continue
            with wave.open(l["sortie"], "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
                w.writeframes(b"\0\0" * 22050)
            faites.append({"sortie": l["sortie"]})
        return {"prises": faites}

    def entendre(self, chemin):
        from backend.studio.drama3 import sans_consignes

        return next(sans_consignes(l["texte"]) for l in self.lignes if l["sortie"] == chemin)


def lire(textes, dossier, voix=None, moteur=None):
    moteur = moteur or Moteur()
    return synthetiser(textes, str(dossier), voix=voix, generer=moteur, ecouter=moteur.entendre)


def test_aucun_texte_ne_produit_rien_a_synthetiser(tmp_path):
    assert synthetiser([], str(tmp_path)) == Narration()


def test_un_wav_par_replique_avec_sa_duree(tmp_path):
    n = lire([("intro", "Bonsoir."), ("fin", "À demain.")], tmp_path)
    assert n.reussie and n.voix == narration.VOIX_DEFAUT and n.appareil == "gpu"
    assert [Path(s.chemin).name for s in n.segments] == ["000_intro.wav", "001_fin.wav"]
    assert all(Path(s.chemin).is_file() and s.duree_s == 0.5 for s in n.segments)


def test_une_consigne_de_jeu_part_au_modele_mais_ne_s_attend_pas_a_l_oreille(tmp_path):
    """Comptée comme du texte, « [tender, moved] » ferait rejeter toutes les prises par Whisper."""
    moteur = Moteur()
    n = lire([("a", "[tender, moved] Il est revenu.")], tmp_path, moteur=moteur)
    assert n.reussie and n.segments[0].prises[0]["juste"]
    assert all(l["texte"].startswith("[tender, moved]") for l in moteur.lignes) and len(moteur.lignes) == 3


def test_une_replique_faite_seulement_de_consignes_est_vide(tmp_path):
    assert lire([("a", "[sigh]")], tmp_path).segments[0].erreur == "réplique vide"


def test_une_tirade_est_refusee_sans_couter_les_autres(tmp_path):
    """2026-12-17 : sur une tirade de 45 s, les phrases se répétaient ; réplique par réplique, aucune erreur."""
    moteur = Moteur()
    n = lire([("long", "Elle monte vers le trône. " * 30), ("court", "Merci.")], tmp_path, moteur=moteur)
    assert "coupez-la" in n.segments[0].erreur and n.segments[1].reussi
    assert {l["texte"] for l in moteur.lignes} == {"Merci."}


@pytest.mark.parametrize("ancienne", ["supertonic/F1", "piper/fr_FR-siwis-medium", "zonos/rupert", "chaine/voix6", "drama/../../etc"])
def test_les_anciennes_voix_et_les_chemins_sont_refuses(tmp_path, ancienne):
    with pytest.raises(VoixIndisponible, match="refusée"):
        lire([("a", "x")], tmp_path, voix=ancienne)


def test_une_voix_inconnue_est_refusee_avec_son_nom(tmp_path):
    """Pas de repli silencieux : le montage ferait entendre une voix que personne n'a choisie."""
    with pytest.raises(VoixIndisponible, match="drama/hera.*drama/chaine"):
        lire([("a", "x")], tmp_path, voix="drama/hera")


def test_l_identifiant_nomme_un_fichier_pas_un_chemin(tmp_path):
    n = lire([("../../evade", "x")], tmp_path)
    assert Path(n.segments[0].chemin).parent == tmp_path


def test_un_segment_en_echec_ne_fait_pas_echouer_les_autres(tmp_path):
    n = lire([("a", "Bonjour."), ("b", "Xyzzy."), ("c", "Merci.")], tmp_path, moteur=Moteur(muet_sur=("Xyzzy",)))
    assert [s.reussi for s in n.segments] == [True, False, True]
    assert n.segments[1].erreur and not n.reussie


def test_une_replique_vide_est_rapportee(tmp_path):
    assert lire([("a", "   ")], tmp_path).segments[0].erreur == "réplique vide"


def test_whisper_ecoute_dans_la_langue_de_la_voix(tmp_path, monkeypatch):
    langues = []
    monkeypatch.setattr(narration, "_ecouter", lambda chemin, langue="fr": langues.append(langue) or "He looked back.")
    n = synthetiser([("a", "He looked back.")], str(tmp_path), voix="drama/rupert", generer=Moteur())
    assert n.reussie and set(langues) == {"en"}


def test_les_repliques_sont_aussi_rendues_bout_a_bout(tmp_path):
    """Le nœud Montage ne prend qu'une voix : le 2026-11-16, le premier montage fait
    depuis l'écran n'a pu poser que la première des deux répliques."""
    n = lire([("a", "Un."), ("b", "Deux.")], tmp_path)
    assert n.complete and Path(n.complete).name == narration.NOM_COMPLETE
    with wave.open(n.complete, "rb") as w:
        duree = w.getnframes() / w.getframerate()
    assert duree == pytest.approx(0.5 + narration.PAUSE_S + 0.5, abs=1e-3)


def test_une_seule_replique_n_ecrit_pas_de_piste_complete(tmp_path):
    n = lire([("a", "Un.")], tmp_path)
    assert n.complete is None and len(list(tmp_path.glob("*.wav"))) == 1
