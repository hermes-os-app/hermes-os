"""Une seule détection du matériel, et l'admission qui s'en sert (roadmap commerciale, phase 1.1).

L'incident : sur une machine NVIDIA, `vram_physique` ne lisait que le sysfs AMD et rendait `None` ; l'admission refusait
tout modèle et le cockpit montrait une carte absente. Et l'ancien lecteur `nvidia-smi` de `GPUMonitor` jetait la mesure
entière dès qu'une seconde carte était branchée.

**Simulé, non démontré** : aucune carte NVIDIA, aucun Windows, aucun Mac n'a servi ici. Les sorties NVIDIA suivent la
documentation de `nvidia-smi --query-gpu` ; seule la RX 6800 est une vraie lecture (sysfs, /proc) du 2026-12-23.
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.runtime.resources import materiel as m
from backend.runtime.resources import vram_physique
from backend.runtime.resources.gpu_monitor import GPUMonitor

MIO, GIO = 1024 ** 2, 1024 ** 3

RTX_4070 = "NVIDIA GeForce RTX 4070, 12282, 845, 11175, 41, 3\n"
DEUX_CARTES = ("NVIDIA GeForce GTX 1650, 4096, 10, 4000, 35, 0\n"
               "NVIDIA GeForce RTX 3090, 24576, 1200, 23000, 52, 17\n")


@pytest.fixture(autouse=True)
def _sans_pilote_reel(monkeypatch):
    """Ni NVML ni `nvidia-smi` de la machine qui exécute la suite, ni mémoire d'un test à l'autre."""
    monkeypatch.setattr(m, "_cartes_nvml", lambda nvml=None: None)
    monkeypatch.setattr(m, "_dernier_nvidia_smi", (float("-inf"), None))


def _machine(tmp_path: Path, *cartes: dict[str, str], memoire_kio: int = 32602288) -> Path:
    """Une racine de système : `/proc` et `/sys/class/drm` d'une machine, carte par carte."""
    (tmp_path / "proc").mkdir(exist_ok=True)
    (tmp_path / "proc/meminfo").write_text(
        f"MemTotal:       {memoire_kio} kB\nMemFree:         1000000 kB\nMemAvailable:   20000000 kB\n")
    (tmp_path / "proc/cpuinfo").write_text(
        "processor\t: 0\nmodel name\t: 13th Gen Intel(R) Core(TM) i5-13500\n\nprocessor\t: 1\n"
        "model name\t: 13th Gen Intel(R) Core(TM) i5-13500\n")
    for i, fichiers in enumerate(cartes):
        d = tmp_path / f"sys/class/drm/card{i}/device"
        d.mkdir(parents=True)
        for nom, valeur in fichiers.items():
            (d / nom).write_text(valeur + "\n")
        (tmp_path / f"sys/class/drm/card{i}-DP-1").mkdir()  # un connecteur n'est pas une carte
    return tmp_path


RX_6800 = {"vendor": "0x1002", "device": "0x73bf", "revision": "0xc3",
           "mem_info_vram_total": "17163091968", "mem_info_vram_used": "580603904"}
IGPU_RYZEN = {"vendor": "0x1002", "device": "0x164e", "mem_info_vram_total": str(512 * MIO),
              "mem_info_vram_used": str(100 * MIO)}
RTX_SANS_COMPTEUR = {"vendor": "0x10de", "device": "0x2786"}


def _smi(sortie: str | None):
    return lambda commande: sortie if commande[0] == "nvidia-smi" else None


# ── Les machines ───────────────────────────────────────────────────────────

def test_la_machine_de_reference_est_lue_comme_avant(tmp_path):
    """Les valeurs relevées sur la vraie RX 6800 : le chemin AMD ne régresse pas."""
    r = _machine(tmp_path, RX_6800)
    machine = m.detecter("Linux", racine=r, executer=_smi(None))

    carte = machine.carte_de_service
    assert (carte.constructeur, carte.vram_totale, carte.vram_occupee) == (m.AMD, 17163091968, 580603904)
    assert machine.processeur == "13th Gen Intel(R) Core(TM) i5-13500" and machine.fils == 2
    assert machine.ram_totale == 32602288 * 1024
    assert vram_physique.vram_total_linux(sysfs_root=r / "sys/class/drm") == 17163091968
    assert vram_physique.occupation_physique_linux(sysfs_root=r / "sys/class/drm") == 580603904


def test_une_machine_sans_carte_est_cpu_seul_pas_une_erreur(tmp_path):
    machine = m.detecter("Linux", racine=_machine(tmp_path), executer=_smi(None))
    assert machine.cartes == () and machine.carte_de_service is None
    assert machine.pris_en_charge and machine.ram_totale


def test_une_rtx_est_lue_par_nvidia_smi(tmp_path):
    machine = m.detecter("Linux", racine=_machine(tmp_path, RTX_SANS_COMPTEUR), executer=_smi(RTX_4070))
    carte = machine.carte_de_service
    assert carte.modele == "NVIDIA GeForce RTX 4070" and carte.vram_totale == 12282 * MIO
    # 845 annoncés, mais 12282 - 11175 = 1107 réellement pris : le pilote ne compte pas ce qu'il se réserve.
    assert carte.vram_occupee == 1107 * MIO


def test_deux_cartes_nvidia_ne_se_jettent_plus_l_une_l_autre(tmp_path):
    """Avant : la sortie entière coupée à la virgule, `float("0\\nNVIDIA…")` levait, et plus aucune mesure."""
    machine = m.detecter("Linux", racine=_machine(tmp_path, RTX_SANS_COMPTEUR), executer=_smi(DEUX_CARTES))
    assert len(machine.cartes) == 2
    # 4 Go à côté de 24 : la petite reste à l'écran, elle ralentirait tout le modèle.
    assert m.cartes_de_service(machine.cartes) == (machine.carte_de_service,)
    assert machine.carte_de_service.vram_totale == 24576 * MIO


def _cartes(*go, constructeur=m.NVIDIA):
    return tuple(m.Carte(constructeur, f"carte {i}", g * GIO, 0, "essai") for i, g in enumerate(go))


@pytest.mark.parametrize("go, retenues, place", [((12, 12), 2, 23.0), ((24,), 1, 24.0), ((24, 4), 1, 24.0), ((24, 8), 2, 31.0), ((8, 6, 6), 3, 18.0)])
def test_plusieurs_cartes_de_la_meme_marque_servent_ensemble(go, retenues, place):
    """Demandé le 2026-12-31 : jusque-là, la seconde carte d'un PC ne servait à rien."""
    machine = m.Materiel("Linux", "x86_64", "", 8, 64 * GIO, None, _cartes(*go))
    assert len(m.cartes_de_service(machine.cartes)) == retenues and machine.place_gio() == place


def test_deux_marques_ne_s_additionnent_pas():
    machine = m.Materiel("Linux", "x86_64", "", 8, 64 * GIO, None, _cartes(16) + _cartes(12, constructeur=m.AMD))
    assert machine.place_gio() == 16.0 and machine.vram_de_service == 16 * GIO


def test_un_portable_ryzen_et_rtx_ne_somme_pas_deux_memoires(tmp_path):
    r = _machine(tmp_path, IGPU_RYZEN, RTX_SANS_COMPTEUR)
    machine = m.detecter("Linux", racine=r, executer=_smi(RTX_4070))
    assert {c.constructeur for c in machine.cartes} == {m.AMD, m.NVIDIA}
    assert machine.carte_de_service.vram_totale == 12282 * MIO


@pytest.mark.parametrize("sortie", [None, "", "NVIDIA GeForce RTX 4070, [N/A], [N/A], [N/A], [N/A], [N/A]\n"])
def test_une_carte_nvidia_muette_reste_dans_la_liste_sans_chiffre(tmp_path, sortie):
    """« Pas de carte » autorise en CPU, « carte illisible » doit refuser : la liste garde la différence (A-15)."""
    machine = m.detecter("Linux", racine=_machine(tmp_path, RTX_SANS_COMPTEUR), executer=_smi(sortie))
    assert len(machine.cartes) == 1 and machine.cartes[0].vram_occupee is None
    assert machine.remarques


def test_une_machine_amd_ne_lance_jamais_nvidia_smi(tmp_path):
    """La carte est relue deux fois par seconde par le cockpit : un processus à chaque fois, pour rien."""
    lances = []
    m.cartes_linux(_machine(tmp_path, RX_6800) / "sys/class/drm", executer=lambda c: lances.append(c))
    assert lances == []


def test_wsl_n_a_que_dev_dxg_et_trouve_quand_meme_la_carte(tmp_path):
    r = _machine(tmp_path)
    (r / "dev").mkdir()
    (r / "dev/dxg").write_text("")
    assert m.detecter("Linux", racine=r, executer=_smi(RTX_4070)).carte_de_service.constructeur == m.NVIDIA


# ── NVML ───────────────────────────────────────────────────────────────────

def _nvml(total=12 * GIO, utilisee=1 * GIO, libre=10 * GIO, casse=None):
    def memoire(_):
        if casse:
            raise RuntimeError(casse)
        return SimpleNamespace(total=total, used=utilisee, free=libre)
    fermetures = []
    return SimpleNamespace(
        nvmlInit=lambda: None, nvmlShutdown=lambda: fermetures.append(1), nvmlDeviceGetCount=lambda: 1,
        nvmlDeviceGetHandleByIndex=lambda i: i, nvmlDeviceGetName=lambda h: b"NVIDIA GeForce RTX 4070",
        nvmlDeviceGetMemoryInfo=memoire, nvmlDeviceGetTemperature=lambda h, t: 44,
        nvmlDeviceGetUtilizationRates=lambda h: SimpleNamespace(gpu=12), fermetures=fermetures)


def test_nvml_passe_avant_nvidia_smi(monkeypatch):
    monkeypatch.undo()  # le vrai lecteur NVML, sur un faux module
    carte, = m.cartes_nvidia(_smi(DEUX_CARTES), _nvml())
    assert (carte.source, carte.vram_occupee, carte.temperature) == ("nvml", 2 * GIO, 44.0)


def test_nvml_en_erreur_laisse_la_place_a_nvidia_smi_et_se_ferme(monkeypatch):
    monkeypatch.undo()
    faux = _nvml(casse="Driver/library version mismatch")
    assert m.cartes_nvidia(_smi(RTX_4070), faux)[0].source == "nvidia-smi"
    assert faux.fermetures == [1]


# ── L'admission sur une RTX ────────────────────────────────────────────────

@pytest.fixture
def rtx(tmp_path, monkeypatch):
    """Une machine RTX jusqu'au processus : un vrai exécutable `nvidia-smi` sur le PATH, factice."""
    if os.name == "nt":
        pytest.skip("script shell")
    racine = _machine(tmp_path, RTX_SANS_COMPTEUR) / "sys/class/drm"
    script = tmp_path / "bin/nvidia-smi"
    script.parent.mkdir()

    def repondre(sortie: str) -> Path:
        script.write_text(f"#!/bin/sh\nprintf '%s' '{sortie}'\n")
        script.chmod(0o755)
        monkeypatch.setattr(m, "_dernier_nvidia_smi", (float("-inf"), None))
        return racine
    monkeypatch.setenv("PATH", f"{script.parent}:{os.environ['PATH']}")
    return repondre


def test_vram_physique_mesure_une_rtx(rtx):
    racine = rtx(RTX_4070)
    assert vram_physique.vram_total_linux(sysfs_root=racine) == 12282 * MIO
    assert vram_physique.occupation_physique_octets(sysfs_root=racine, platform_name="Linux") == 1107 * MIO


def test_sans_mesure_on_refuse_meme_quand_la_capacite_est_connue(rtx):
    """Le contrat de `vram_physique` : `None`, jamais 0, dès que l'occupation manque."""
    racine = rtx("NVIDIA GeForce RTX 4070, 12282, [N/A], [N/A], 41, 3\n")
    assert vram_physique.vram_total_linux(sysfs_root=racine) == 12282 * MIO
    assert vram_physique.occupation_physique_octets(sysfs_root=racine, platform_name="Linux") is None


def test_le_moniteur_d_admission_dit_nvidia_et_non_amd(rtx, monkeypatch):
    racine = rtx(RTX_4070)
    moniteur = GPUMonitor()
    monkeypatch.setattr(moniteur, "_try_rocm_smi", lambda: None)
    monkeypatch.setattr(moniteur, "_avec_temperature", lambda info: info)
    info = moniteur._poll_now()
    assert (info.vendor, info.vram_total_bytes, info.vram_used_bytes) == ("NVIDIA", 12282 * MIO, 1107 * MIO)
    assert info.occupation_mesuree


def test_le_moniteur_avoue_une_rtx_dont_l_occupation_est_illisible(rtx, monkeypatch):
    """Elle s'affichait « AMD GPU (amdgpu) » ; surtout, elle ne doit jamais passer pour une carte vide."""
    racine = rtx("NVIDIA GeForce RTX 4070, 12282, [N/A], [N/A], 41, 3\n")
    vraies = m.cartes_linux
    monkeypatch.setattr(m, "cartes_linux", lambda *_, **__: vraies(racine))
    moniteur = GPUMonitor()
    monkeypatch.setattr(moniteur, "_try_rocm_smi", lambda: None)
    monkeypatch.setattr(moniteur, "_avec_temperature", lambda info: info)
    info = moniteur._poll_now()
    assert info.vendor == "NVIDIA" and info.vram_total_bytes == 12282 * MIO
    assert info.occupation_mesuree is False


# ── Windows et Apple, simulés ──────────────────────────────────────────────

def test_windows_attribue_le_compteur_a_la_plus_grande_carte():
    machine = m.detecter("Windows", executer=_smi(None), occupation=lambda: 3 * GIO, adaptateurs=[
        ("AMD Radeon(TM) Graphics", 512 * MIO), ("AMD Radeon RX 6800", 17163091968)])
    occupees = {c.modele: c.vram_occupee for c in machine.cartes}
    assert occupees == {"AMD Radeon(TM) Graphics": None, "AMD Radeon RX 6800": 3 * GIO}


def test_windows_nvidia_n_est_pas_comptee_deux_fois():
    machine = m.detecter("Windows", executer=_smi(RTX_4070), occupation=lambda: None,
                         adaptateurs=[("NVIDIA GeForce RTX 4070", 12282 * MIO)])
    assert [c.source for c in machine.cartes] == ["nvidia-smi"]


def test_un_compteur_windows_muet_ne_devient_pas_zero():
    machine = m.detecter("Windows", executer=_smi(None), occupation=lambda: None,
                         adaptateurs=[("Intel(R) Arc(TM) A770", 16 * GIO)])
    assert machine.cartes[0].constructeur == m.INTEL and machine.cartes[0].vram_occupee is None


def test_apple_est_decrit_et_non_pris_en_charge():
    reponses = {"hw.memsize": "34359738368\n", "machdep.cpu.brand_string": "Apple M3 Pro\n"}
    mac = m.detecter("Darwin", executer=lambda c: reponses.get(c[-1]), architecture="arm64")
    assert mac.memoire_unifiee and not mac.pris_en_charge
    assert mac.ram_totale == 32 * GIO and mac.carte_de_service is None
