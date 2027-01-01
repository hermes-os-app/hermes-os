"""Indicateur de puissance électrique (2026-10-16).

Le risque que ces tests ferment : afficher « 212 W » comme la consommation
du PC alors que c'est la puce graphique seule, ou inventer un chiffre CPU
quand le compteur est fermé. Faux sysfs sur tmp_path ; le dernier test lit
la vraie machine si elle a un capteur, et le dit sinon.
"""
from __future__ import annotations

import os

import pytest

from backend.runtime.resources import puissance


@pytest.fixture(autouse=True)
def _propre():
    puissance.oublier()
    yield
    puissance.oublier()


def _gpu(tmp_path, microwatts="215000000"):
    f = tmp_path / "power1_average"
    f.write_text(microwatts)
    return f


def _rapl(tmp_path, energie: int, plage: int = 262143328850):
    d = tmp_path / "powercap" / "intel-rapl:0"
    d.mkdir(parents=True, exist_ok=True)
    (d / "energy_uj").write_text(str(energie))
    (d / "max_energy_range_uj").write_text(str(plage))
    (d / "name").write_text("package-0")
    return tmp_path / "powercap"


class _Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_le_gpu_mesure_est_dit_partiel_jamais_total(tmp_path):
    r = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=tmp_path / "rien")
    gpu = r["composants"][0]
    assert gpu["statut"] == "mesure" and gpu["watts"] == 215.0 and "pas la carte entière" in gpu["portee"]
    assert r["mesure_partielle_w"] == 215.0 and r["perimetre"] == "GPU"
    assert r["total_pc_mesure"] is False
    assert "pas la consommation totale du PC" in r["avertissement"]


def test_rapl_absent_est_indisponible_sans_chiffre_invente(tmp_path):
    r = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=tmp_path / "rien")
    cpu = r["composants"][1]
    assert cpu["statut"] == "indisponible" and "watts" not in cpu


@pytest.mark.skipif(os.geteuid() == 0, reason="root lit tout : la permission ne peut pas manquer")
def test_rapl_ferme_par_le_noyau_dit_pourquoi(tmp_path):
    racine = _rapl(tmp_path, 1_000_000)
    os.chmod(racine / "intel-rapl:0" / "energy_uj", 0o000)
    cpu = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine)["composants"][1]
    assert cpu["statut"] == "indisponible" and "root" in cpu["raison"] and "CVE-2020-8694" in cpu["raison"]


def test_rapl_lisible_premiere_lecture_en_attente_puis_moyenne(tmp_path):
    h = _Horloge()
    racine = _rapl(tmp_path, 10_000_000)
    r1 = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine, horloge=h)
    assert r1["composants"][1]["statut"] == "en_attente"
    assert r1["mesure_partielle_w"] == 215.0  # le CPU en attente n'entre pas dans la somme
    h.t += 5.0
    (racine / "intel-rapl:0" / "energy_uj").write_text(str(10_000_000 + 5 * 42_000_000))  # 42 W
    r2 = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine, horloge=h)
    cpu = r2["composants"][1]
    assert cpu["statut"] == "mesure" and cpu["watts"] == 42.0
    assert r2["mesure_partielle_w"] == 257.0 and r2["perimetre"] == "GPU + CPU"


def test_le_tour_du_compteur_rapl_est_compte(tmp_path):
    h = _Horloge()
    racine = _rapl(tmp_path, 999_000_000, plage=1_000_000_000)
    puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine, horloge=h)
    h.t += 2.0
    (racine / "intel-rapl:0" / "energy_uj").write_text("19_000_000".replace("_", ""))  # +20 J en 2 s
    cpu = puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine, horloge=h)["composants"][1]
    assert cpu["statut"] == "mesure" and cpu["watts"] == 10.0


def test_un_ecart_trop_court_ou_trop_long_ne_fait_pas_une_moyenne(tmp_path):
    h = _Horloge()
    racine = _rapl(tmp_path, 0)
    puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine, horloge=h)
    h.t += 0.1
    assert puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine,
                             horloge=h)["composants"][1]["statut"] == "en_attente"
    h.t += 500
    assert puissance.mesurer(fichier_gpu=_gpu(tmp_path), racine_rapl=racine,
                             horloge=h)["composants"][1]["statut"] == "en_attente"


def test_aucun_capteur_aucune_somme(tmp_path):
    r = puissance.mesurer(fichier_gpu=tmp_path / "absent", racine_rapl=tmp_path / "rien")
    assert r["mesure_partielle_w"] is None and r["perimetre"] == "aucun"
    assert r["composants"][0]["statut"] == "indisponible"


def test_la_route_rend_la_mesure_de_la_machine():
    import asyncio

    from backend.api.routes.system import system_puissance

    r = asyncio.run(system_puissance())
    assert r["total_pc_mesure"] is False
    statuts = {c["composant"]: c["statut"] for c in r["composants"]}
    assert set(statuts) == {"gpu", "cpu"}
    for c in r["composants"]:
        assert ("watts" in c) == (c["statut"] == "mesure")
