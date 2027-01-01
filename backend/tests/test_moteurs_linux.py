"""Le moteur llama.cpp posé tout seul sous Linux : dans une machine neuve, un modèle arrivait sans rien pour le lire (2026-12-31)."""
from __future__ import annotations

import io
import os
import tarfile
from types import SimpleNamespace

import pytest

from backend.installation import registre, service
from backend.installation.commandes import AttenteUtilisateur
from backend.runtime import moteur as moteurs
from backend.runtime import paliers
from backend.runtime.resources.materiel import AMD, INTEL, NVIDIA
from installer import moteurs_linux as ml
from installer.modeles import TelechargementRefuse

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Linux seulement ; Windows a `moteurs_windows.py`")


def _pc(constructeur=AMD, vram=16.0):
    return paliers.sur_le_papier(paliers.Palier("x", "x", vram, vram) if constructeur else paliers.CPU_SEUL, 32.0, constructeur or AMD)


@pytest.mark.parametrize("constructeur,cuda,attendu", [
    (AMD, (0, 0), ("vulkan", "cpu")), (INTEL, (0, 0), ("vulkan", "cpu")), (None, (0, 0), ("cpu",)),
    (NVIDIA, (13, 5), ("cuda-13.5", "vulkan", "cpu")), (NVIDIA, (12, 9), ("cuda-12.8", "vulkan", "cpu")),
    # Un pilote trop vieux n'exécute aucune archive CUDA : Vulkan, jamais le processeur en silence.
    (NVIDIA, (11, 8), ("vulkan", "cpu")), (NVIDIA, (0, 0), ("vulkan", "cpu"))])
def test_chaque_carte_a_son_archive(constructeur, cuda, attendu):
    assert ml.archives_pour(_pc(constructeur), cuda) == attendu


def _archive(tmp_path, membres):
    f = tmp_path / "a.tar.gz"
    with tarfile.open(f, "w:gz") as t:
        for nom, contenu in membres.items():
            i = tarfile.TarInfo(nom)
            i.size, i.mode = len(contenu), 0o755
            t.addfile(i, io.BytesIO(contenu))
    return f


def test_le_moteur_se_pose_a_plat_et_un_echec_garde_l_ancien(tmp_path):
    recu = _archive(tmp_path, {"llama-b1/llama-server": b"neuf", "llama-b1/libllama.so.1": b"lib"})
    cible = tmp_path / "moteur"
    cible.mkdir()
    (cible / "llama-server").write_text("ancien")
    refus = lambda b, f, c: moteurs.Moteur(b, f, "", False, "bibliothèque manquante")
    with pytest.raises(TelechargementRefuse, match="bibliothèque manquante"):
        ml.poser("vulkan", cible, _pc(), recevoir=lambda *a, **k: recu, verifier=refus, noter=lambda m: None)
    assert (cible / "llama-server").read_text() == "ancien"
    bon = lambda b, f, c: moteurs.Moteur(b, f, "Vulkan0", True, "Vulkan0")
    m = ml.poser("vulkan", cible, _pc(), recevoir=lambda *a, **k: recu, verifier=bon, noter=lambda m: None)
    assert m.binaire == str(cible / "llama-server") and (cible / "llama-server").read_bytes() == b"neuf" and (cible / "libllama.so.1").is_file()
    assert os.access(cible / "llama-server", os.X_OK)


def test_une_archive_ne_sort_pas_de_son_dossier(tmp_path):
    recu = _archive(tmp_path, {"llama-b1/../../dehors": b"x"})
    with pytest.raises((tarfile.TarError, OSError)):
        ml.poser("cpu", tmp_path / "m" / "moteur", _pc(None), recevoir=lambda *a, **k: recu, noter=lambda m: None)
    assert not (tmp_path / "dehors").exists() and not (tmp_path / "m" / "dehors").exists()


def _reglages(monkeypatch, tmp_path, binaire="/usr/bin/llama-server"):
    r = SimpleNamespace(llamacpp_binary=binaire, llamacpp_device="ROCm0")
    monkeypatch.setattr("backend.core.config.get_settings", lambda: r)
    monkeypatch.setattr("installer.systeme.RACINE", tmp_path)
    monkeypatch.setattr("installer.etapes.environnement_des_lanceurs", lambda: tmp_path / "environment")
    monkeypatch.setattr(ml, "version_cuda", lambda s: (0, 0))
    return r


def test_un_moteur_qui_convient_n_est_jamais_remplace(tmp_path, monkeypatch):
    """Celui qui est compilé pour la carte va plus vite que l'archive : ni téléchargement, ni réglage touché."""
    r = _reglages(monkeypatch, tmp_path, "/le/mien")
    monkeypatch.setattr(moteurs, "choisir", lambda m, b: (moteurs.Moteur("/le/mien", moteurs.HIP, "ROCm0", True, "ok"), []))
    monkeypatch.setattr(ml, "poser", lambda *a, **k: pytest.fail("téléchargé"))
    assert ml.assurer(lambda m: None, materiel=_pc()).binaire == "/le/mien"
    assert r.llamacpp_binary == "/le/mien" and not (tmp_path / ".env").exists()


def test_sans_moteur_il_se_pose_et_le_serveur_le_prend_sans_redemarrer(tmp_path, monkeypatch):
    from backend.runtime import llamacpp_server as serveurs

    r, gerant = _reglages(monkeypatch, tmp_path), SimpleNamespace(_binary="/usr/bin/llama-server")
    monkeypatch.setattr(serveurs, "_manager", gerant)
    monkeypatch.setattr(moteurs, "choisir", lambda m, b: (None, []))
    vus = []

    def poser(archive, *a, **k):
        vus.append(archive)
        if archive == "vulkan":
            raise TelechargementRefuse("pilote absent")
        return moteurs.Moteur("/m/llama-server", moteurs.CPU, "none", True, "processeur seul")

    monkeypatch.setattr(ml, "poser", poser)
    ml.assurer(lambda m: None, materiel=_pc())
    assert vus == ["vulkan", "cpu"] and r.llamacpp_binary == gerant._binary == "/m/llama-server" and r.llamacpp_device == "none"
    assert "LLAMACPP_BINARY=/m/llama-server" in (tmp_path / ".env").read_text()


def test_le_modele_principal_ne_part_pas_sur_le_processeur(monkeypatch):
    """Huit gigaoctets pour un modèle dix fois trop lent : le pilote qui manque se dit avant."""
    monkeypatch.setattr(ml, "assurer", lambda noter: moteurs.Moteur("/m", moteurs.CPU, "none", True, "processeur seul"))
    with pytest.raises(AttenteUtilisateur, match="pilote Vulkan"):
        registre.assurer_le_moteur(lambda m: None, avec_carte=True)
    registre.assurer_le_moteur(lambda m: None)


def test_le_moteur_passe_avant_le_modele_meme_deja_present(monkeypatch):
    par = {e.id: e.moteur for e in registre.elements()}
    assert par["base"] and par["principal"] and par["embedding"] and not (par["ecoute"] or par["parole"] or par["decide"] or par["agent"])
    ordre: list[str] = []

    async def essai(noter):
        ordre.append("essai")
        return "ok"

    monkeypatch.setattr(registre, "assurer_le_moteur", lambda noter, avec_carte: ordre.append(f"moteur {avec_carte}"))
    monkeypatch.setattr(service, "_resultat", lambda *a: None)
    service._un(registre.Element("principal", "P", "", "modele", present=lambda: True, essai=essai, moteur=True))
    assert ordre == ["moteur True", "essai"]
