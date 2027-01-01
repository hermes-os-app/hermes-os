"""`python -m backend.sauvegardes` : la copie de la semaine, puis l'essai de restauration s'il est dû.

`--estimer` dit ce qui partirait, sans rien écrire. `--tester` ne fait que l'essai."""
from __future__ import annotations

import json
import logging
import sys

from backend.sauvegardes import copie


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO)
    if argv == ["--appliquer-reprise"]:
        from backend.sauvegardes import valise

        print(json.dumps(valise.appliquer(), ensure_ascii=False))
        return 0
    if argv == ["--estimer"]:
        print(json.dumps(copie.estimer(), ensure_ascii=False, indent=1))
        return 0
    if argv not in ([], ["--tester"]):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        r = copie.resultats() if argv else copie.sauvegarder()
    except copie.SauvegardeImpossible as exc:
        print(exc, file=sys.stderr)
        return 1
    echecs = [] if argv else [r[c]["raison"] for c in ("echec_copie", "echec_chiffree") if r.get(c)]
    if argv or copie.essai_du():
        essai = copie.tester_la_restauration()
        echecs += [] if essai["fait"] else [essai["detail"]]
    for e in echecs:
        print(e, file=sys.stderr)
    return 1 if echecs else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
