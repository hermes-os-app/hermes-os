"""§9.3 A-1 — énergie par jeton depuis `power1_average` (amdgpu).

Incidents que ces tests empêchent :

* une intégrale arrêtée à la fin de l'appel : le capteur est une moyenne
  glissante qui traîne ~0,4 s (mesuré 2026-09-29, RX 6800 : 31 → 180 W en
  0,4 s au démarrage d'un décodage), et la queue perdue sous-estimerait
  l'énergie de chaque appel court ;
* un « 0 J » là où rien n'a été mesuré — un banc sans capteur doit dire
  `None`, pas un modèle miraculeusement sobre ;
* une ventilation prefill/décodage affichée comme précise quand le prefill
  a duré moins que le retard du capteur ;
* un J/jeton **brut** qui mesure le temps mort : sur un run Quick réel
  d'Ornith (2026-09-29), les réponses de moins d'une seconde affichaient
  7 à 11 J/jeton contre 2,8 à 5,3 pour les longues — la traîne et le repos
  pesaient plus que le décodage. Le J/jeton est marginal.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.benchmark_suite import energie
from backend.benchmark_suite.energie import TRAINE_S, Wattmetre, bilan, capteur_puissance


def _carte(racine: Path, nom: str, vram: int, watts: int, *, pilote: str = "amdgpu") -> Path:
    device = racine / nom / "device"
    hwmon = device / "hwmon" / "hwmon0"
    hwmon.mkdir(parents=True)
    (device / "mem_info_vram_total").write_text(str(vram))
    (hwmon / "name").write_text(pilote)
    (hwmon / "power1_average").write_text(str(watts * 1_000_000))
    return hwmon / "power1_average"


def test_le_capteur_est_celui_de_la_carte_qui_porte_la_vram(tmp_path: Path) -> None:
    _carte(tmp_path, "card0", 512 * 2**20, 10)  # iGPU
    dgpu = _carte(tmp_path, "card1", 16 * 2**30, 31)
    _carte(tmp_path, "card2", 32 * 2**30, 5, pilote="nouveau")

    assert capteur_puissance(sysfs_root=tmp_path) == dgpu
    assert energie.lire_watts(dgpu) == 31.0


def test_sans_capteur_rien_n_est_invente(tmp_path: Path) -> None:
    assert capteur_puissance(sysfs_root=tmp_path) is None
    resultat = bilan([], debut=0.0, premier_jeton=0.1, fin=1.0,
                     jetons_sortie=10, repos_w=None)
    assert resultat["energy_j"] is None
    assert resultat["joules_per_output_token"] is None


def test_l_integrale_compte_la_traine_du_capteur() -> None:
    # 100 W constants de 0 à 2 s, puis la queue retardée jusqu'à 2 + TRAINE_S.
    pas = 0.1
    serie = [(round(i * pas, 3), 100.0) for i in range(int((2 + TRAINE_S) / pas) + 1)]

    r = bilan(serie, debut=0.0, premier_jeton=1.0, fin=2.0,
              jetons_sortie=50, repos_w=30.0)

    assert r["energy_j"] == pytest.approx(100.0 * (2 + TRAINE_S), rel=1e-6)
    assert r["energy_prefill_j"] == pytest.approx(100.0, rel=1e-6)
    assert r["energy_decode_j"] == pytest.approx(100.0 * (1 + TRAINE_S), rel=1e-6)
    # Marginal : 30 W de repos retirés sur les 1,5 s de décodage (traîne
    # comprise) — (150 - 45) / 50 jetons. Le brut reste dans energy_decode_j.
    assert r["joules_per_output_token"] == pytest.approx((100.0 - 30.0) * (1 + TRAINE_S) / 50, rel=1e-3)
    assert r["power_avg_w"] == pytest.approx(100.0)
    assert r["power_idle_w"] == 30.0
    assert r["prefill_fiable"] is True


def test_un_decodage_trop_court_n_a_pas_de_joules_par_jeton() -> None:
    """5 jetons en 0,05 s sortaient à 4 J/jeton (run Quick réel) : la
    traîne du capteur divisée par cinq, pas une mesure du modèle."""
    serie = [(i * 0.1, 70.0) for i in range(12)]
    r = bilan(serie, debut=0.0, premier_jeton=0.5, fin=0.55,
              jetons_sortie=5, repos_w=33.0)
    assert r["decode_fiable"] is False
    assert r["joules_per_output_token"] is None
    assert r["energy_decode_j"] is not None  # le brut reste publié


def test_un_prefill_plus_court_que_le_retard_n_est_pas_fiable() -> None:
    serie = [(i * 0.1, 150.0) for i in range(30)]
    r = bilan(serie, debut=0.0, premier_jeton=0.1, fin=2.0,
              jetons_sortie=10, repos_w=None)
    assert r["prefill_fiable"] is False
    assert r["energy_prefill_j"] is not None


def test_le_wattmetre_echantillonne_et_attend_la_traine(tmp_path: Path, monkeypatch) -> None:
    fichier = _carte(tmp_path, "card1", 16 * 2**30, 120)
    monkeypatch.setattr(energie, "TRAINE_S", 0.2)
    monkeypatch.setattr(energie, "PAS_S", 0.02)

    async def mesurer() -> Wattmetre:
        w = Wattmetre(fichier)
        w.demarrer()
        await asyncio.sleep(0.1)
        await w.arreter()
        return w

    w = asyncio.run(mesurer())
    assert w.repos_w == 120.0
    assert len(w.echantillons) >= 5
    assert w.echantillons[-1][0] - w.echantillons[0][0] >= 0.25


def test_l_appel_mesure_porte_l_energie(tmp_path: Path, monkeypatch) -> None:
    from backend.benchmark_suite.telemetry import measured_call
    from backend.connectors.ollama_client import StreamChunk

    fichier = _carte(tmp_path, "card1", 16 * 2**30, 180)
    monkeypatch.setattr(energie, "capteur_puissance", lambda **_k: fichier)
    monkeypatch.setattr(energie, "TRAINE_S", 0.1)
    monkeypatch.setattr(energie, "PAS_S", 0.02)

    class _Client:
        async def chat_events(self, model, messages, **_k):
            await asyncio.sleep(0.05)
            yield StreamChunk(kind="content", text="ok")
            await asyncio.sleep(0.1)
            yield StreamChunk(kind="usage", text="", data={"completion_tokens": 4, "prompt_tokens": 3})

    _, _, t = asyncio.run(measured_call(_Client(), "m", [], num_ctx=2048))

    assert t.energy_j is not None and t.energy_j > 0
    assert t.power_avg_w == pytest.approx(180.0)
    # Décodage de 0,1 s : sous le seuil de résolution du capteur.
    assert t.decode_fiable is False
    assert t.joules_per_output_token is None
    assert t.energy_decode_j > 0
    # La durée reste celle de l'appel : la traîne du wattmètre n'y entre pas.
    assert t.duration_s < 0.15 + 0.1
