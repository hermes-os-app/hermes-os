"""Les disques branchés où ranger autre chose que l'original : un autre disque que celui des données."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

_SYSTEMES = ("/boot", "/efi", "/nix", "/snap", "/var")


def autres_disques(reference: Path) -> list[dict[str, Any]]:
    """Les points de montage inscriptibles d'un autre périphérique que `reference`, du plus libre au moins libre.

    Lus sur la machine et jamais écrits dans le code : `/mnt/HDD1` n'existe que chez l'opérateur."""
    import psutil

    ici = _peripherique(reference)
    trouves: dict[str, dict[str, Any]] = {}
    for p in psutil.disk_partitions(all=False):
        if {"cdrom", "ro"} & set(p.opts.split(",")):  # une image de DVD montée n'est pas un disque de sauvegarde
            continue
        if p.device == ici or p.mountpoint == "/" or p.mountpoint.startswith(_SYSTEMES) or not os.access(p.mountpoint, os.W_OK):
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        trouves.setdefault(p.device, {"point": p.mountpoint, "libre": u.free, "total": u.total})
    return sorted(trouves.values(), key=lambda d: -d["libre"])


def _peripherique(chemin: Path) -> str:
    """Le périphérique qui porte `chemin`. Pas `st_dev` : chaque sous-volume btrfs a le sien, et `/home` passait pour un
    autre disque que `/`."""
    import psutil

    reel = str(Path(chemin).resolve())
    portes = [p for p in psutil.disk_partitions(all=False)
              if Path(reel).is_relative_to(p.mountpoint)]
    return max(portes, key=lambda p: len(p.mountpoint)).device if portes else ""
