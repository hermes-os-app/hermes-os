"""`derniere.json` : ce que Hermes OS lit pour savoir qu'une version est publiée (`backend/maj/exe.py`).

    python packaging/windows/publier.py <installeur.exe> --version 2026.12.25.41 --commit <sha> --depuis <sha> -o derniere.json

Les nouveautés sont les titres du CHANGELOG ajoutés depuis la version précédente, dépersonnalisés comme le reste du paquet.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RACINE), str(Path(__file__).resolve().parent)]

from assembler import INTERDITS  # noqa: E402
from installer.maj_windows import empreinte  # noqa: E402

MAX = 12


def nouveautes(diff: str) -> list[str]:
    titres = [re.sub(r"\s*\(\d{4}-\d\d-\d\d[^)]*\)\s*$", "", t).strip() for t in re.findall(r"^\+## (.+)$", diff, re.MULTILINE)]
    return [t for t in titres if not INTERDITS.search(t)][:MAX] or ["Corrections et améliorations internes"]


def diff_changelog(depuis: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{7,40}", depuis or ""):
        return ""
    r = subprocess.run(["git", "diff", "-U0", f"{depuis}..HEAD", "--", "CHANGELOG.md"], cwd=RACINE, capture_output=True, text=True, encoding="utf-8")
    return r.stdout if r.returncode == 0 else ""


def fiche(exe: Path, version: str, commit: str, diff: str) -> dict:
    return {"version": version, "commit": commit, "sha256": empreinte(exe), "taille": exe.stat().st_size, "nouveautes": nouveautes(diff)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("exe", type=Path)
    p.add_argument("--version", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--depuis", default="")
    p.add_argument("-o", "--sortie", type=Path, required=True)
    a = p.parse_args()
    a.sortie.write_text(json.dumps(fiche(a.exe, a.version, a.commit, diff_changelog(a.depuis)), ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
