"""Bibliothèque de profils vocaux : un nom n'est pas un chemin, un clonage a
un consentement, une archive n'est pas crue sur parole.

Chaque test nomme le défaut qu'il empêche de revenir (Voice Center, passe 2).
"""
from __future__ import annotations

import io
import json
import math
import struct
import wave
import zipfile

import pytest

from backend.voice import profils as vp


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    return tmp_path


def wav(duree=4.0, amplitude=8000, fs=16000) -> bytes:
    sortie = io.BytesIO()
    with wave.open(sortie, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(fs)
        w.writeframes(b"".join(
            struct.pack("<h", int(amplitude * math.sin(i / 20))) for i in range(int(duree * fs))))
    return sortie.getvalue()


def test_un_nom_hostile_ne_devient_pas_un_chemin(donnees):
    """Le nom est une étiquette : l'identifiant est un UUID, le dossier reste
    dans la bibliothèque."""
    p = vp.creer(nom="../../etc/x", origine="description")
    assert p["id"] != p["nom"] and (donnees / "voix" / "profils" / p["id"] / "profil.json").is_file()
    for mauvais in ("../x", "pocket/../../x", "A" * 32, "", "0" * 31):
        with pytest.raises(vp.ProfilIntrouvable):
            vp.lire(mauvais)


def test_un_lien_symbolique_est_refuse(donnees):
    cible = donnees / "ailleurs"
    cible.mkdir()
    faux = "f" * 32
    (donnees / "voix" / "profils").mkdir(parents=True, exist_ok=True)
    (donnees / "voix" / "profils" / faux).symlink_to(cible, target_is_directory=True)
    with pytest.raises(vp.ProfilIntrouvable):
        vp.lire(faux)
    assert vp.lister() == []


def test_le_clonage_exige_un_consentement_horodate():
    with pytest.raises(vp.ConsentementRequis):
        vp.creer(nom="Clone", origine="echantillon")
    p = vp.creer(nom="Clone", origine="echantillon", consentement=True, attestant="moi")
    assert p["consentement"]["atteste"] and p["consentement"]["horodatage"]


def test_un_profil_corrompu_ne_cache_pas_les_autres(donnees):
    bon = vp.creer(nom="Bon", origine="description")
    mauvais = vp.creer(nom="Mauvais", origine="description")
    (donnees / "voix" / "profils" / mauvais["id"] / "profil.json").write_text("{tronqué")
    assert [p["id"] for p in vp.lister()] == [bon["id"]]


@pytest.mark.parametrize("octets,motif", [
    (b"RIFFnimporte quoi", "illisible"),
    (wav(duree=1.0), "trop court"),
    (wav(duree=90.0, fs=8000), "trop long"),
    (wav(amplitude=0), "silencieux"),
])
def test_un_audio_se_valide_sur_ses_octets(octets, motif):
    p = vp.creer(nom="A", origine="description")
    with pytest.raises(vp.AudioInvalide, match=motif):
        vp.poser_reference(p["id"], octets)
    assert vp.lire(p["id"])["reference"] is None


def test_changer_la_reference_invalide_les_rendus():
    p = vp.creer(nom="A", origine="description")
    vp.poser_reference(p["id"], wav())
    vp.marquer_rendu(p["id"], "pocket_tts", "pret")
    vp.poser_reference(p["id"], wav(duree=5.0))
    assert vp.lire(p["id"])["rendus"]["pocket_tts"]["statut"] == "a_preparer"


def test_un_seul_profil_par_defaut_et_il_ne_se_supprime_pas():
    a, b = vp.creer(nom="A", origine="description"), vp.creer(nom="B", origine="description")
    vp.definir_defaut(a["id"])
    vp.definir_defaut(b["id"])
    assert [p["id"] for p in vp.lister() if p["par_defaut"]] == [b["id"]]
    with pytest.raises(vp.SuppressionRefusee, match="par défaut"):
        vp.supprimer(b["id"])
    with pytest.raises(vp.SuppressionRefusee, match="contexte"):
        vp.supprimer(a["id"], references=[a["id"]])
    vp.supprimer(a["id"])
    assert vp.identifiant_par_defaut() == b["id"]


def test_dupliquer_copie_la_reference_mais_pas_les_rendus():
    p = vp.creer(nom="A", origine="echantillon", consentement=True)
    vp.poser_reference(p["id"], wav())
    vp.marquer_rendu(p["id"], "pocket_tts", "pret")
    c = vp.dupliquer(p["id"])
    assert c["id"] != p["id"] and vp.chemin_reference(c["id"]).is_file()
    assert c["rendus"]["pocket_tts"]["statut"] == "a_preparer" and not c["par_defaut"]


def test_export_import_regenere_l_identifiant_et_revalide_l_audio():
    p = vp.creer(nom="A", origine="echantillon", consentement=True)
    vp.poser_reference(p["id"], wav(), transcription="bonjour")
    vp.marquer_rendu(p["id"], "pocket_tts", "pret")
    i = vp.importer(vp.exporter(p["id"]))
    assert i["id"] != p["id"] and i["reference"]["transcription"] == "bonjour" and i["rendus"] == {}


def _archive(profil: dict, **fichiers: bytes) -> bytes:
    sortie = io.BytesIO()
    with zipfile.ZipFile(sortie, "w") as z:
        z.writestr("profil.json", json.dumps(profil))
        for nom, contenu in fichiers.items():
            z.writestr(nom.replace("__", "../").replace("_wav", ".wav"), contenu)
    return sortie.getvalue()


def test_une_archive_n_est_pas_crue_sur_parole():
    with pytest.raises(vp.ArchiveInvalide):
        vp.importer(b"pas un zip")
    with pytest.raises(vp.ArchiveInvalide, match="inattendu"):
        vp.importer(_archive({"nom": "x", "origine": "description"}, __evil=b"x"))
    with pytest.raises(vp.ConsentementRequis):
        vp.importer(_archive({"nom": "x", "origine": "echantillon"}))
    with pytest.raises(vp.AudioInvalide):
        vp.importer(_archive({"nom": "x", "origine": "description"}, reference_wav=b"RIFFx"))
    assert vp.lister() == []  # aucun profil à moitié importé
