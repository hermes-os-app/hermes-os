"""Dans quel pays se trouve cette installation : certaines licences de modèles excluent des territoires.

Lu sur la machine (région de Windows, fuseau horaire, puis langue), jamais demandé à un service de localisation. Ce n'est qu'une
supposition : l'écran la montre et l'utilisateur la corrige. Sans réponse, aucun pays n'est inventé.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

UNION_EUROPEENNE = frozenset("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
ZONEINFO = Path("/usr/share/zoneinfo")
FUSEAU = Path("/etc/localtime")


def valide(code: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{2}", code))


def _windows() -> str:
    import ctypes

    tampon = ctypes.create_unicode_buffer(16)
    lus = ctypes.windll.kernel32.GetUserDefaultGeoName(tampon, 16)  # type: ignore[attr-defined]
    return tampon.value.upper() if lus else ""


def _du_fuseau(lien: Path = FUSEAU, base: Path = ZONEINFO) -> str:
    try:
        nom = str(lien.resolve()).split("zoneinfo/", 1)[1]
        lignes = (base / "zone.tab").read_text(encoding="utf-8").splitlines()
    except (OSError, IndexError):
        return ""
    return next((c[0] for c in (l.split("\t") for l in lignes if not l.startswith("#")) if len(c) > 2 and c[2] == nom), "")


def _de_la_langue(env: dict[str, str]) -> str:
    for cle in ("LC_ALL", "LC_MONETARY", "LANG"):
        trouve = re.match(r"[a-z]{2,3}_([A-Z]{2})", env.get(cle, ""))
        if trouve:
            return trouve[1]
    return ""


def deviner() -> str:
    try:
        code = _windows() if sys.platform == "win32" else _du_fuseau() or _de_la_langue(dict(os.environ))
    except (OSError, AttributeError):
        code = ""
    return code if valide(code) else ""


def exclu(pays: str, territoires: list[str]) -> bool:
    """`UE` vaut pour ses vingt-sept pays."""
    return pays in territoires or ("UE" in territoires and pays in UNION_EUROPEENNE)
