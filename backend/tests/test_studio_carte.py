"""Le Studio sur une Radeon et sous Linux (2026-12-31) : avant, tout ce qui n'était pas NVIDIA sous Windows était refusé."""
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte
from installer import studio_carte as s
from installer import studio_windows


def _carte(modele, constructeur=AMD, vram=16):
    return Carte(constructeur=constructeur, modele=modele, vram_totale=vram * GIO, vram_occupee=0, source="essai")


@pytest.mark.parametrize("modele, famille", [
    ("Navi 21 [Radeon RX 6800/6800 XT / 6900 XT]", "gfx1030"), ("AMD Radeon RX 6800", "gfx1030"), ("AMD Radeon RX 6700 XT", "gfx1031"),
    ("Navi 23 [Radeon RX 6600/6600 XT/6600M]", "gfx1032"), ("AMD Radeon RX 6500 XT", "gfx1034"), ("AMD Radeon RX 7900 XTX", ""),
    ("AMD Radeon RX 7600", ""), ("Navi 48 [Radeon RX 9070/9070 XT]", ""), ("AMD Radeon RX 9060 XT", ""),
    ("Navi 10 [Radeon RX 5600 OEM/5600 XT / 5700/5700 XT]", None), ("AMD Radeon RX 580", None)])
def test_chaque_radeon_a_sa_famille(modele, famille):
    assert s.famille_amd(modele) == famille


def test_seule_une_carte_qui_ne_peut_pas_est_refusee():
    assert not s.empechement(_carte("AMD Radeon RX 7800 XT"), "Windows") and not s.empechement(_carte("AMD Radeon RX 6800"), "Linux")
    assert not s.empechement(_carte("RTX 3060 Ti", NVIDIA, 8), "Linux")
    assert "8 Go" in s.empechement(_carte("RTX 3050", NVIDIA, 6), "Windows")
    assert "RX 6000" in s.empechement(_carte("AMD Radeon RX 5700"), "Linux")
    assert s.empechement(None, "Linux") and s.empechement(_carte("RTX", NVIDIA), "Darwin")


def test_le_pytorch_suit_la_carte_et_le_systeme():
    """Le `torch` de PyPI est celui de NVIDIA : une Radeon l'aurait reçu, et calculé sur le processeur."""
    assert s.pytorch(_carte("RTX", NVIDIA), "Windows") == [] == s.pytorch(_carte("AMD Radeon RX 7900 XTX"), "Windows")
    assert "https://download.pytorch.org/whl/rocm7.2" in s.pytorch(_carte("Navi 21 [Radeon RX 6800]"), "Linux")
    assert "torch[device-gfx1030]==2.13.0+rocm10.0.0" in s.pytorch(_carte("AMD Radeon RX 6800"), "Windows")
    assert "torch[device-gfx1031]==2.13.0+rocm10.0.0" in s.pytorch(_carte("Navi 22 [Radeon RX 6700]"), "Linux")
    assert s.pytorch(_carte("RTX", NVIDIA), "Linux", (13, 0))[1].endswith("cu130")
    assert s.pytorch(_carte("RTX", NVIDIA), "Linux", (12, 8))[1].endswith("cu126")


def test_une_radeon_sans_droit_sur_kfd_est_dite(tmp_path, monkeypatch):
    kfd = tmp_path / "kfd"
    assert s.droits_sur_la_carte(_carte("RX 6800"), kfd) == ""  # pas de ROCm dans le noyau : un autre message s'en charge
    kfd.write_text("")
    assert s.droits_sur_la_carte(_carte("RX 6800"), kfd) == ""
    monkeypatch.setattr(s.os, "access", lambda *_: False)
    assert "usermod" in s.droits_sur_la_carte(_carte("RX 6800"), kfd) and not s.droits_sur_la_carte(_carte("RTX", NVIDIA), kfd)


class _Ex:
    windows, systeme, racine, a_blanc = False, "Linux", Path(__file__).resolve().parents[2], False

    def __init__(self):
        self.lances = []

    def dire(self, texte=""): ...

    def lancer(self, commande, **_):
        mots = [str(m) for m in commande]
        self.lances.append(mots)
        if mots[1:3] == ["-m", "venv"]:
            python = Path(mots[3]) / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.write_text("")
        return 0


def _source(f, dossier, *, url, **_):
    dossier.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dossier / f.local, "w") as z:
        z.writestr("ComfyUI-0.49.0/main.py", "")
        z.writestr("ComfyUI-0.49.0/requirements.txt", "torch\n")
        z.writestr("ComfyUI-0.49.0/models/vide", "")
    return dossier / f.local


def test_sous_linux_pytorch_passe_avant_les_dependances_de_comfyui(tmp_path, monkeypatch):
    ex = _Ex()
    monkeypatch.setattr(studio_windows, "detecter", lambda: SimpleNamespace(carte_de_service=_carte("Navi 21 [Radeon RX 6800]")))
    monkeypatch.setattr(s.installer_comfyui_linux, "__kwdefaults__", {"recevoir": _source})
    monkeypatch.setattr(studio_windows, "installer_noeuds", lambda *a, **k: None)
    monkeypatch.setattr(studio_windows, "dossier_donnees", lambda: tmp_path / "donnees")
    lanceurs = tmp_path / "environment"
    monkeypatch.setattr("installer.etapes.environnement_des_lanceurs", lambda: lanceurs)
    assert studio_windows.installer(ex, tmp_path / "studio", modeles=False) == 0
    pip = [m for m in ex.lances if "pip" in m]
    assert "https://download.pytorch.org/whl/rocm7.2" in pip[0] and pip[1][-1].endswith("requirements.txt")
    texte = lanceurs.read_text()
    assert "HERMES_STUDIO_PROFIL=leger" in texte and 'HERMES_COMFYUI_ARGS="--disable-auto-launch' in texte
    assert "HERMES_STUDIO_PROFIL=leger" in (tmp_path / "donnees" / "config" / "studio.env").read_text()
    # Relancer ne refait rien et ne perd rien.
    ex.lances.clear()
    modele = tmp_path / "studio" / "ComfyUI_linux" / "ComfyUI" / "models" / "a.safetensors"
    modele.write_text("x")
    assert studio_windows.installer(ex, tmp_path / "studio", modeles=False) == 0
    assert not ex.lances and modele.is_file()
    # Une nouvelle version garde les modèles.
    monkeypatch.setattr(studio_windows, "VERSION", "v9")
    studio_windows.installer(ex, tmp_path / "studio", modeles=False)
    assert modele.read_text() == "x"


def test_une_installation_coupee_avant_la_fin_reprend(tmp_path):
    ex = _Ex()
    racine = s.installer_comfyui_linux(ex, tmp_path, "v1", recevoir=_source)
    assert not (racine / "hermes-version.txt").exists()
    s.terminer_comfyui_linux(ex, racine, "v1")
    assert (racine / "hermes-version.txt").read_text() == "v1"


def test_le_triton_general_n_ecrase_pas_celui_des_radeon(tmp_path):
    """2026-12-31, premier rendu réel d'un Studio neuf sur RX 6800 : « unsupported target: gfx1030 »."""
    assert not s.triton_amd_present(tmp_path)
    (tmp_path / "venv/lib/python3.12/site-packages/triton_rocm-3.8.0.dist-info").mkdir(parents=True)
    assert s.triton_amd_present(tmp_path)
    assert s.besoins_radeon("einops\nTriton\ntriton>=3.0 ; sys_platform == 'linux'\ntriton-rocm\nnumpy\n") == "einops\ntriton-rocm\nnumpy\n"
