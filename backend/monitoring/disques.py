"""Les disques physiques de la machine et ce qu'on sait de leur occupation.

Demandé le 2026-09-27 pour le Cockpit : trois disques — un NVMe (Omarchy
et Windows) et deux HDD NTFS. `system_monitor` ne connaissait que le
système de fichiers du répertoire courant, c'est-à-dire un seul des trois.

Tout vient de fichiers, rien n'est exécuté : `/sys/block` pour le matériel,
la base udev (`/run/udev/data`) pour le système de fichiers et l'étiquette,
`/proc/self/mounts` pour savoir ce qui est monté, `shutil.disk_usage` pour
l'occupation.

**Une partition non montée n'a pas d'occupation connue.** Le NTFS ne se
lit pas sans montage ; plutôt qu'un 0 % ou une estimation, la partition
est rendue avec `occupation_mesuree: False`, et le disque additionne
seulement ce qu'il a réellement mesuré — `taille_mesuree_octets` dit sur
quelle part de sa capacité porte le chiffre.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

#: Périphériques qui ne sont pas des disques : boucles, swap compressé,
#: mappages (lus via leurs partitions sous-jacentes).
_IGNORES = ("loop", "zram", "ram", "dm-", "sr", "md")

#: En dessous, c'est une partition de service (MSR Windows, EFI de 16 Mo) :
#: la lister noierait les trois vraies partitions sous le bruit.
_TAILLE_MINIMALE = 256 * 1024 * 1024


def _lire(chemin: Path) -> str:
    try:
        return chemin.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _udev(dev_numero: str, racine_udev: Path) -> dict[str, str]:
    proprietes: dict[str, str] = {}
    for ligne in _lire(racine_udev / f"b{dev_numero}").splitlines():
        if ligne.startswith("E:") and "=" in ligne:
            cle, valeur = ligne[2:].split("=", 1)
            proprietes[cle] = valeur
    return proprietes


def _montages(fichier_mounts: Path, racine_dev: Path) -> dict[str, str]:
    """Chemin réel du périphérique → premier point de montage.

    Un btrfs à sous-volumes apparaît quatre fois : on garde le premier,
    l'occupation est celle du volume entier quel que soit le sous-volume.
    """
    vus: dict[str, str] = {}
    for ligne in _lire(fichier_mounts).splitlines():
        champs = ligne.split()
        if len(champs) < 2 or not champs[0].startswith(str(racine_dev) + "/"):
            continue
        source = os.path.realpath(champs[0])
        point = champs[1].replace("\\040", " ")
        vus.setdefault(source, point)
    return vus


def _occupation(point: str) -> tuple[int, int] | None:
    try:
        usage = shutil.disk_usage(point)
    except OSError:
        return None
    return usage.total, usage.used


def lister_disques(
    racine_sys: Path = Path("/sys/block"),
    racine_udev: Path = Path("/run/udev/data"),
    fichier_mounts: Path = Path("/proc/self/mounts"),
    racine_dev: Path = Path("/dev"),
) -> list[dict[str, Any]]:
    montages = _montages(fichier_mounts, racine_dev)
    disques: list[dict[str, Any]] = []
    if not racine_sys.is_dir():
        return disques
    for entree in sorted(racine_sys.iterdir()):
        nom = entree.name
        if nom.startswith(_IGNORES):
            continue
        secteurs = _lire(entree / "size")
        if not secteurs.isdigit() or int(secteurs) == 0:
            continue
        rotatif = _lire(entree / "queue" / "rotational") == "1"
        modele = _lire(entree / "device" / "model")
        type_ = "nvme" if nom.startswith("nvme") else ("hdd" if rotatif else "ssd")
        partitions: list[dict[str, Any]] = []
        for part in sorted(p for p in entree.iterdir() if p.name.startswith(nom) and (p / "partition").exists()):
            taille = int(_lire(part / "size") or 0) * 512
            if taille < _TAILLE_MINIMALE:
                continue
            udev = _udev(_lire(part / "dev"), racine_udev)
            # Un volume chiffré se monte par son mappage (`dm-0`), jamais
            # par la partition LUKS elle-même.
            candidats = [str(racine_dev / part.name)]
            holders = part / "holders"
            if holders.is_dir():
                for h in holders.iterdir():
                    candidats.append(str(racine_dev / h.name))
                    # Le système de fichiers est celui du mappage, pas
                    # `crypto_LUKS` que porte la partition.
                    udev_dm = _udev(_lire(racine_sys / h.name / "dev"), racine_udev)
                    if udev_dm.get("ID_FS_TYPE"):
                        udev = udev_dm
            point = next((montages[c] for c in candidats if c in montages), None)
            occ = _occupation(point) if point else None
            partitions.append({
                "nom": part.name,
                "etiquette": udev.get("ID_FS_LABEL") or None,
                "systeme_fichiers": udev.get("ID_FS_TYPE") or None,
                "chiffre": any(c != candidats[0] for c in candidats),
                "taille_octets": occ[0] if occ else taille,
                "monte_sur": point,
                "utilise_octets": occ[1] if occ else None,
                "occupation_mesuree": occ is not None,
            })
        mesurees = [p for p in partitions if p["occupation_mesuree"]]
        disques.append({
            "nom": nom,
            "modele": " ".join(modele.split()) or None,
            "type": type_,
            "taille_octets": int(secteurs) * 512,
            "partitions": partitions,
            "utilise_octets": sum(p["utilise_octets"] for p in mesurees) if mesurees else None,
            "taille_mesuree_octets": sum(p["taille_octets"] for p in mesurees),
            "occupation_mesuree": bool(mesurees),
        })
    return disques
