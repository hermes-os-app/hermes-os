from __future__ import annotations

from pathlib import Path

from backend.runtime.resources import vram_physique


def _racine(tmp_path: Path) -> Path:
    racine = tmp_path / "card1" / "device"
    racine.mkdir(parents=True)
    return racine


def test_linux_sysfs_lit_total_et_occupation(tmp_path):
    racine = _racine(tmp_path)

    (racine / "mem_info_vram_total").write_text("17163091968\n", encoding="ascii")
    (racine / "mem_info_vram_used").write_text("775815168\n", encoding="ascii")

    total = vram_physique.vram_total_linux(sysfs_root=tmp_path)
    used = vram_physique.occupation_physique_linux(sysfs_root=tmp_path)

    assert total == 17163091968
    assert used == 775815168
    assert used <= total


def test_linux_sysfs_borne_une_occupation_superieure_a_la_capacite(tmp_path):
    racine = _racine(tmp_path)

    (racine / "mem_info_vram_total").write_text("100\n", encoding="ascii")
    (racine / "mem_info_vram_used").write_text("150\n", encoding="ascii")

    used = vram_physique.occupation_physique_linux(sysfs_root=tmp_path)

    assert used == 100


def test_linux_sysfs_capacite_reste_lisible_si_occupation_absente(tmp_path):
    racine = _racine(tmp_path)

    (racine / "mem_info_vram_total").write_text("17163091968\n", encoding="ascii")

    assert vram_physique.vram_total_linux(sysfs_root=tmp_path) == 17163091968
    assert vram_physique.occupation_physique_linux(sysfs_root=tmp_path) is None


def test_linux_sysfs_rejette_une_valeur_invalide(tmp_path):
    racine = _racine(tmp_path)

    (racine / "mem_info_vram_total").write_text("abc\n", encoding="ascii")
    (racine / "mem_info_vram_used").write_text("100\n", encoding="ascii")

    assert vram_physique.vram_total_linux(sysfs_root=tmp_path) is None
    assert vram_physique.occupation_physique_linux(sysfs_root=tmp_path) is None


def test_linux_sysfs_absent_retourne_none(tmp_path):
    (tmp_path / "card1" / "device").mkdir(parents=True)

    assert vram_physique.vram_total_linux(sysfs_root=tmp_path) is None
    assert vram_physique.occupation_physique_linux(sysfs_root=tmp_path) is None


def test_linux_sysfs_agrege_plusieurs_cartes(tmp_path):
    racine1 = tmp_path / "card0" / "device"
    racine2 = tmp_path / "card1" / "device"
    racine1.mkdir(parents=True)
    racine2.mkdir(parents=True)

    (racine1 / "mem_info_vram_total").write_text("1000\n", encoding="ascii")
    (racine1 / "mem_info_vram_used").write_text("200\n", encoding="ascii")
    (racine2 / "mem_info_vram_total").write_text("2000\n", encoding="ascii")
    (racine2 / "mem_info_vram_used").write_text("500\n", encoding="ascii")

    assert vram_physique.vram_total_linux(sysfs_root=tmp_path) == 3000
    assert vram_physique.occupation_physique_linux(sysfs_root=tmp_path) == 700
