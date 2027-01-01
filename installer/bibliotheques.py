"""Les bibliothèques Visual C++ de Microsoft, posées à côté des programmes qui les demandent.

Un Windows neuf ne les a pas, et ni llama.cpp ni ses archives ne les portent : `llama-server` s'arrêtait sans un mot (machine
virtuelle, 2026-12-25 ; les machines de GitHub les ont toutes). L'installeur de Microsoft veut un administrateur ; posées dans le dossier du
programme, elles n'en demandent pas. Le `.exe` les livre dans `outils/vc` (`packaging/windows/assembler.py`).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from .systeme import RACINE

NOMS = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll", "vcruntime140.dll",
        "vcruntime140_1.dll", "vcruntime140_threads.dll", "concrt140.dll", "vcomp140.dll")


def poser(programme: Path, *, source: Path = RACINE / "outils" / "vc") -> int:
    """Dans chaque dossier de `programme` qui contient un `.exe`. Une bibliothèque déjà là reste. Rend le nombre de copies."""
    if not source.is_dir():
        return 0
    copies = 0
    for dossier in {e.parent for e in Path(programme).rglob("*.exe")}:
        for dll in source.glob("*.dll"):
            if not (dossier / dll.name).exists():
                shutil.copyfile(dll, dossier / dll.name)
                copies += 1
    return copies
