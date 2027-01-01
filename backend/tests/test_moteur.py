"""Un llama-server est retenu parce qu'il annonce la carte, pas parce qu'il existe (roadmap commerciale, phase 1.4).

L'incident : `-dev ROCm0` était écrit en dur dans `resolve_profile`. Sur toute autre carte, le serveur refusait un
appareil inconnu ; et un paquet compilé pour le processeur, lui, démarrait sans rien dire, dix fois plus lent.

Les sorties de `--list-devices` HIP et Vulkan sont **réelles** (RX 6800, 2026-12-23). CUDA et le processeur seul sont
**simulés, non démontrés**, au même format.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.runtime import moteur as mo
from backend.runtime.resources.materiel import AMD, GIO, INTEL, NVIDIA, Carte, Materiel

VERSION = "version: 1.2.0-dev (build 13368, commit 7b923e60a)\nbuilt with Clang 24.0.0 for Linux x86_64\n"
HIP_SEUL = "Available devices:\n  ROCm0: AMD Radeon RX 6800 (16368 MiB, 16302 MiB free)\n"
HIP_ET_VULKAN = HIP_SEUL + "  Vulkan0: AMD Radeon RX 6800 (RADV NAVI21) (16368 MiB, 15818 MiB free)\n"
CUDA_4070 = "Available devices:\n  CUDA0: NVIDIA GeForce RTX 4070 (11873 MiB, 11000 MiB free)\n"
SANS_APPAREIL = "Available devices:\n  (none)\n"

RX_6800 = Carte(AMD, "RX 6800", 17163091968, 575856640, "sysfs", "73bf", "c3")
RTX_4070 = Carte(NVIDIA, "NVIDIA GeForce RTX 4070", 12282 * 1024 ** 2, 0, "nvidia-smi")


def _machine(*cartes: Carte, **autres) -> Materiel:
    return Materiel("Linux", "x86_64", "cpu", 8, 32 * 1024 ** 3, None, cartes, **autres)


@pytest.fixture
def binaire(tmp_path):
    def creer(nom: str = "llama-server") -> str:
        f = tmp_path / nom
        f.write_text("")
        f.chmod(0o755)
        return str(f)
    return creer


def _reponses(liste: str | None, version: str | None = VERSION):
    return lambda commande: version if commande[-1] == "--version" else liste


def test_la_vraie_sortie_hip_est_retenue(binaire):
    m = mo.verifier(binaire(), mo.HIP, RX_6800, _reponses(HIP_SEUL))
    assert (m.retenu, m.appareil, m.version) == (True, "ROCm0", "1.2.0-dev (build 13368, commit 7b923e60a)")


def test_un_binaire_double_choisit_l_appareil_de_la_famille_demandee(binaire):
    b = binaire()
    assert mo.verifier(b, mo.HIP, RX_6800, _reponses(HIP_ET_VULKAN)).appareil == "ROCm0"
    assert mo.verifier(b, mo.VULKAN, RX_6800, _reponses(HIP_ET_VULKAN)).appareil == "Vulkan0"


@pytest.mark.parametrize("liste", [SANS_APPAREIL, "", None])
def test_un_paquet_processeur_n_est_pas_retenu_pour_une_carte(binaire, liste):
    """Il se lance très bien : c'est exactement ce qui rendait la lenteur invisible."""
    m = mo.verifier(binaire(), mo.CUDA, RTX_4070, _reponses(liste))
    assert not m.retenu and "aucun appareil" in m.raison


def test_un_binaire_qui_ne_se_lance_pas_est_refuse(binaire):
    m = mo.verifier(binaire(), mo.CUDA, RTX_4070, _reponses(CUDA_4070, version=None))
    assert not m.retenu and "ne se lance pas" in m.raison


def test_un_binaire_absent_ou_non_executable_est_refuse(tmp_path):
    f = tmp_path / "llama-server"
    assert "introuvable" in mo.verifier(str(f), mo.CPU).raison
    f.write_text("")
    f.chmod(0o644)
    assert "non exécutable" in mo.verifier(str(f), mo.CPU).raison


def test_l_igpu_d_un_portable_n_est_pas_pris_pour_la_carte(binaire):
    portable = ("Available devices:\n  Vulkan0: AMD Radeon 780M (RADV) (2048 MiB, 1900 MiB free)\n"
                "  Vulkan1: NVIDIA GeForce RTX 4070 (12282 MiB, 11000 MiB free)\n")
    assert mo.verifier(binaire(), mo.VULKAN, RTX_4070, _reponses(portable)).appareil == "Vulkan1"
    seul = portable.rsplit("\n", 2)[0] + "\n"
    refus = mo.verifier(binaire(), mo.VULKAN, RTX_4070, _reponses(seul))
    assert not refus.retenu and "pas la carte détectée" in refus.raison


def test_l_ordre_des_familles_suit_la_carte():
    assert mo.backends_pour(_machine(RX_6800))[0] == mo.HIP
    assert mo.backends_pour(_machine(RTX_4070))[0] == mo.CUDA
    assert mo.backends_pour(_machine(Carte(INTEL, "Arc", 16 * 1024 ** 3, None, "registre Windows")))[0] == mo.VULKAN
    assert mo.backends_pour(_machine()) == (mo.CPU,)
    assert mo.backends_pour(_machine(pris_en_charge=False)) == ()


def test_le_repli_sur_le_processeur_dit_pourquoi_la_carte_est_ecartee(binaire):
    retenu, refuses = mo.choisir(_machine(RTX_4070), binaires=[binaire()], executer=_reponses(SANS_APPAREIL))
    assert (retenu.backend, retenu.appareil) == (mo.CPU, "none")
    assert [r.backend for r in refuses] == [mo.CUDA, mo.VULKAN]


def test_le_binaire_regle_par_l_utilisateur_passe_devant(binaire):
    """Il a mis un Vulkan exprès : un HIP trouvé ailleurs ne le remplace pas."""
    sien, autre = binaire("vulkan"), binaire("hip")
    seul_vulkan = "Available devices:\n  Vulkan0: AMD Radeon RX 6800 (RADV NAVI21) (16368 MiB, 15818 MiB free)\n"

    def executer(commande):
        if commande[-1] == "--version":
            return VERSION
        return seul_vulkan if commande[0] == sien else HIP_SEUL
    retenu, _ = mo.choisir(_machine(RX_6800), sien, binaires=[sien, autre], executer=executer)
    assert (retenu.binaire, retenu.backend) == (sien, mo.VULKAN)


# ── L'appareil jusqu'à la ligne de commande ────────────────────────────────

@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    from backend.runtime import llamacpp_catalog as cat
    from backend.runtime import llamacpp_overrides

    (tmp_path / "m.gguf").write_bytes(b"GGUF")
    monkeypatch.setattr(cat, "load_models_config", lambda: {"llamacpp": {
        "ordinaire": {"gguf": "m.gguf", "context": 65536},
        "epingle": {"gguf": "m.gguf", "context": 65536, "device": "Vulkan0"}}})
    monkeypatch.setattr(llamacpp_overrides, "get_override_store", lambda: SimpleNamespace(get=lambda tag: None))

    def regler(appareil: str):
        monkeypatch.setattr(cat, "get_settings", lambda: SimpleNamespace(
            llamacpp_gguf_dir=str(tmp_path), llamacpp_device=appareil))
        return cat.resolve_profile
    return regler


def test_l_appareil_regle_atteint_le_profil_servi(catalogue):
    assert catalogue("CUDA0")("ordinaire", None).device == "CUDA0"
    # Un appareil nommé par le catalogue pour un modèle précis reste celui du catalogue.
    assert catalogue("CUDA0")("epingle", None).device == "Vulkan0"


def test_sans_carte_aucune_couche_n_est_demandee_a_la_carte(catalogue):
    profil = catalogue("none")("ordinaire", None)
    assert (profil.device, profil.gpu_layers) == ("none", 0)


def test_la_machine_de_reference_garde_rocm0_sans_rien_regler():
    from backend.core.config import Settings

    assert Settings.model_fields["llamacpp_device"].default == "ROCm0"


DEUX_CARTES = ("Available devices:\n  CUDA0: NVIDIA GeForce RTX 3060 (12282 MiB, 11800 MiB free)\n"
             "  CUDA1: NVIDIA GeForce RTX 4090 (24564 MiB, 23000 MiB free)\n")


@pytest.mark.parametrize("besoin, attendu", [
    (15.0, ["-dev", "CUDA1", "-sm", "none"]), (22.4, ["-dev", "CUDA1,CUDA0", "-sm", "layer"]), (0, ["-dev", "CUDA1,CUDA0", "-sm", "layer"])])
def test_un_modele_reste_sur_une_carte_tant_qu_il_y_tient(besoin, attendu):
    assert mo.placement("x", "CUDA1,CUDA0", besoin, lambda _: DEUX_CARTES) == attendu


def test_une_seule_carte_ne_coute_aucun_releve():
    """Relever les appareils prend une à trois secondes : à chaque changement de modèle, ce serait sensible."""
    def jamais(_):
        raise AssertionError("relevé inutile")
    assert mo.placement("x", "ROCm0", 9.0, jamais) == ["-dev", "ROCm0", "-sm", "none"]
    assert mo.placement("x", "none", 9.0, jamais) == ["-dev", "none", "-sm", "none"]


def test_deux_cartes_identiques_ont_deux_appareils():
    paire = "  CUDA0: RTX 3090 (24576 MiB, 24000 MiB free)\n  CUDA1: RTX 3090 (24576 MiB, 24000 MiB free)\n"
    cartes = tuple(Carte(NVIDIA, "RTX 3090", 24 * GIO, 0, "essai") for _ in range(2))
    assert mo._appareils_de(cartes, mo.appareils(paire)) == ["CUDA0", "CUDA1"]
