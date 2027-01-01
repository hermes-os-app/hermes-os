"""Le Cockpit affiche les trois disques de la machine (2026-09-27).

L'incident qu'on empêche : afficher 0 % — ou une estimation — pour un
disque NTFS non monté dont personne n'a lu l'occupation.
"""
from pathlib import Path

from backend.monitoring.disques import lister_disques


def _bloc(racine: Path, nom: str, secteurs: int, rotatif: str, modele: str) -> Path:
    d = racine / "sys" / nom
    (d / "queue").mkdir(parents=True)
    (d / "device").mkdir()
    (d / "size").write_text(str(secteurs))
    (d / "queue" / "rotational").write_text(rotatif)
    (d / "device" / "model").write_text(modele + "   ")
    return d


def _partition(disque: Path, nom: str, secteurs: int, dev: str, udev: Path, fs: str, label: str) -> Path:
    p = disque / nom
    p.mkdir()
    (p / "partition").write_text("1")
    (p / "size").write_text(str(secteurs))
    (p / "dev").write_text(dev)
    (udev / f"b{dev}").write_text(f"E:ID_FS_TYPE={fs}\nE:ID_FS_LABEL={label}\n")
    return p


def test_un_hdd_ntfs_non_monte_n_a_pas_d_occupation(tmp_path):
    udev = tmp_path / "udev"
    udev.mkdir()
    hdd = _bloc(tmp_path, "sdb", 2_000_000_000, "1", "TOSHIBA")
    _partition(hdd, "sdb1", 32_768, "8:17", udev, "", "")  # MSR 16 Mo
    _partition(hdd, "sdb2", 1_999_000_000, "8:18", udev, "ntfs", "HDD1")
    mounts = tmp_path / "mounts"
    mounts.write_text("")

    (disque,) = lister_disques(tmp_path / "sys", udev, mounts, tmp_path / "dev")

    assert disque["type"] == "hdd" and disque["modele"] == "TOSHIBA"
    assert [p["nom"] for p in disque["partitions"]] == ["sdb2"]
    assert disque["partitions"][0]["systeme_fichiers"] == "ntfs"
    assert disque["occupation_mesuree"] is False
    assert disque["utilise_octets"] is None


def test_un_volume_chiffre_monte_se_mesure_par_son_mappage(tmp_path):
    udev = tmp_path / "udev"
    udev.mkdir()
    nvme = _bloc(tmp_path, "nvme0n1", 2_000_000_000, "0", "KINGSTON")
    p6 = _partition(nvme, "nvme0n1p6", 1_000_000_000, "259:6", udev, "crypto_LUKS", "")
    (p6 / "holders").mkdir()
    (p6 / "holders" / "dm-0").mkdir()
    dm = tmp_path / "sys" / "dm-0"
    dm.mkdir()
    (dm / "dev").write_text("254:0")
    (udev / "b254:0").write_text("E:ID_FS_TYPE=btrfs\nE:ID_FS_LABEL=OMARCHY\n")
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "dm-0").write_text("")
    mounts = tmp_path / "mounts"
    mounts.write_text(f"{dev / 'dm-0'} {tmp_path} btrfs rw 0 0\n{dev / 'dm-0'} /home btrfs rw 0 0\n")

    (disque,) = lister_disques(tmp_path / "sys", udev, mounts, dev)

    (part,) = disque["partitions"]
    assert part["systeme_fichiers"] == "btrfs" and part["chiffre"] is True
    assert part["monte_sur"] == str(tmp_path)
    assert disque["occupation_mesuree"] is True
    assert disque["utilise_octets"] == part["utilise_octets"] > 0
