"""Les jauges du cockpit sous Windows : aussi vives que sous Linux, et les watts avec (2027-01-01).

Relevé sur un Windows 11 à RX 6800 : chaque rafraîchissement ouvrait quatre PowerShell de 3 à 4 s, les barres avançaient toutes les dix
secondes au lieu de 0,5 s, et la case « Watts » restait vide, `power1_average` n'existant que sous Linux. Simulé ici : la CI n'a ni
Windows ni carte. La lecture réelle est au CHANGELOG.
"""
from __future__ import annotations

import asyncio
import subprocess

import pytest

from backend.monitoring import gpu_monitor as gm
from backend.runtime.resources import compteurs_windows, materiel, puissance, temperature_gpu, vram_physique

TOTAL = 17163091968
RTX = "NVIDIA GeForce RTX 3060 Ti, 8192, 2048, 6144, 51, 37, 182.44\n"
#: Le vrai lanceur, gardé avant que la fixture ne le fasse taire.
EXECUTER = materiel._executer


@pytest.fixture(autouse=True)
def _sans_carte_reelle(monkeypatch):
    """Ni la carte de la machine qui joue la suite, ni le relevé gardé par un autre test."""
    monkeypatch.setattr(materiel, "_dernier_nvidia_smi", (float("-inf"), None))
    monkeypatch.setattr(materiel, "_cartes_nvml", lambda nvml=None: None)
    monkeypatch.setattr(materiel, "_executer", lambda *a, **k: None)
    monkeypatch.setattr(compteurs_windows, "_dernier", (float("-inf"), None))
    monkeypatch.setattr("backend.benchmark_suite.energie.capteur_puissance", lambda **_: None)


def _interdit(*_a, **_k):
    raise AssertionError("un programme a été lancé pour un relevé de jauge")


def _moniteur(monkeypatch):
    monkeypatch.setattr(gm, "_run_command", _interdit)
    m = gm.GpuMonitor(None, None, run_command=_interdit, platform_name="Windows")
    monkeypatch.setattr(m, "_read_cpu_load", lambda: 4.0)
    monkeypatch.setattr(m, "_read_memory", lambda: (8.0, 32.0, 0.0, 4.0))
    return m


def test_sous_windows_une_jauge_ne_lance_aucun_programme(monkeypatch):
    monkeypatch.setattr(compteurs_windows, "relever", lambda: compteurs_windows.ReleveCarte(vram_occupee=900_000_000, charge_pct=12.34))
    monkeypatch.setattr(compteurs_windows, "vram_totale", lambda: TOTAL)
    m = _moniteur(monkeypatch)
    complets = []

    async def complet():
        complets.append(1)
        return gm.SystemSnapshot(gpu=None, loaded_models=[], cpu_load_pct=0, ram_used_gb=0, ram_total_gb=0, swap_used_gb=0,
                                 swap_total_gb=0, disk_free_gb=0, disk_total_gb=0)

    monkeypatch.setattr(m, "snapshot", complet)

    async def rafale():
        return [await m.snapshot_rapide() for _ in range(6)]

    derniers = asyncio.run(rafale())
    assert len(complets) == 1
    assert derniers[-1].gpu == gm.GpuStats(vram_used_gb=0.9, vram_total_gb=17.16, temp_c=None, load_pct=12.3)
    assert derniers[-1].ram_used_gb == 8.0


def test_l_occupation_se_lit_sans_powershell_et_y_revient_si_windows_se_tait(monkeypatch):
    monkeypatch.setattr(vram_physique, "_powershell", _interdit)
    monkeypatch.setattr(compteurs_windows, "relever", lambda: compteurs_windows.ReleveCarte(vram_occupee=123, charge_pct=None))
    assert vram_physique.occupation_physique_octets(platform_name="Windows") == 123

    monkeypatch.setattr(compteurs_windows, "relever", lambda: None)
    monkeypatch.setattr(vram_physique, "_powershell", lambda _: "456")
    assert vram_physique.occupation_physique_octets(platform_name="Windows") == 456


def test_un_releve_sert_toute_la_trame_et_se_refait_a_la_suivante(monkeypatch):
    """Trois lecteurs par trame : la charge est un écart entre deux lectures, trois lectures collées la rendaient fausse."""
    collectes = []

    class Pdh:
        def PdhCollectQueryData(self, _requete):  # noqa: N802 - le nom de la fonction de Windows
            collectes.append(1)
            return 0

    monkeypatch.setattr(compteurs_windows, "_session", (Pdh(), None, "memoire", "charge"))
    monkeypatch.setattr(compteurs_windows, "_somme", lambda _pdh, compteur: {"memoire": 5e9, "charge": 250.0}[compteur])
    horloge = [100.0]
    monkeypatch.setattr(compteurs_windows.time, "monotonic", lambda: horloge[0])
    lus = [compteurs_windows.relever() for _ in range(3)]
    assert len(collectes) == 1 and lus[0] == lus[2]
    assert lus[0].vram_occupee == 5_000_000_000 and lus[0].charge_pct == 100.0  # plusieurs moteurs 3D dépassent 100 à eux tous
    horloge[0] += 0.5
    compteurs_windows.relever()
    assert len(collectes) == 2


def test_hors_de_windows_les_compteurs_se_taisent(monkeypatch):
    monkeypatch.setattr(compteurs_windows, "_session", None)
    monkeypatch.setattr(compteurs_windows, "_totale", None)
    monkeypatch.setattr(compteurs_windows.sys, "platform", "linux")
    monkeypatch.setattr(materiel, "adaptateurs_windows", lambda: [])
    assert compteurs_windows.relever() is None and compteurs_windows.vram_totale() is None


def _gpu():
    return puissance.mesurer()["composants"][0]


def test_les_watts_d_une_carte_amd_viennent_de_son_pilote_sous_windows(monkeypatch):
    monkeypatch.setattr(temperature_gpu, "capteurs_bruts", lambda: {8: 32, 23: 139, 27: 44})
    gpu = _gpu()
    assert gpu["statut"] == "mesure" and gpu["watts"] == 139.0 and "pas la carte entière" in gpu["portee"]


def test_les_watts_d_une_carte_nvidia_viennent_de_nvidia_smi(monkeypatch):
    monkeypatch.setattr(materiel, "_executer", lambda *a, **k: RTX)
    monkeypatch.setattr(temperature_gpu, "capteurs_bruts", _interdit)
    gpu = _gpu()
    assert gpu["statut"] == "mesure" and gpu["watts"] == 182.4 and gpu["source"] == "nvidia-smi"


@pytest.mark.parametrize("bruts", [None, {}, {8: 32, 27: 44}, {23: 0}, {23: 2026}])
def test_sans_capteur_sur_aucun_chiffre_n_est_invente(monkeypatch, bruts):
    """2026 est une horloge en MHz : un pilote qui renumérote ses capteurs ne doit pas l'afficher en watts."""
    monkeypatch.setattr(temperature_gpu, "capteurs_bruts", lambda: bruts)
    gpu = _gpu()
    assert gpu["statut"] == "indisponible" and "watts" not in gpu


def test_une_panne_de_nvidia_smi_ne_coupe_pas_les_jauges(monkeypatch):
    def panne(*_a, **_k):
        raise subprocess.TimeoutExpired("nvidia-smi", 5)

    monkeypatch.setattr(materiel, "_executer", EXECUTER)
    monkeypatch.setattr(materiel.subprocess, "run", panne)
    monkeypatch.setattr(temperature_gpu, "capteurs_bruts", lambda: {23: 20})
    assert _gpu()["watts"] == 20.0
