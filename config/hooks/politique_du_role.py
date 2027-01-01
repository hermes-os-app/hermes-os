#!/usr/bin/env python
"""Hook `pre_tool_call` : la politique d'outils du rôle de la Factory.

Séparé de `garde_workspace`, qui ne reçoit que `write_file|patch|read_file|
search_files` : le terminal, les outils MCP, `clarify` et `delegate_task` n'y
passent jamais. Septième et huitième essais du site (2026-10-21) : un rôle en
lecture seule, refusé sur `write_file`, a créé ses fichiers avec
`cat > /workspace/index.html << EOF` — le refus du terminal, écrit dans
`garde_workspace`, n'était jamais appelé. Un hook sans matcher qui couvre
l'outil n'a aucun effet, quel que soit son code.

Ne reçoit une liste que si Hermes OS en a posé une (`HERMES_OS_OUTILS_REFUSES`) :
hors rôle de la Factory, il ne fait rien.
"""
from __future__ import annotations

import json
import sys

from config.hooks.garde_workspace import _arguments, refus_du_role


def main() -> int:
    try:
        charge = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, OSError):
        return 0
    charge = charge if isinstance(charge, dict) else {}
    reponse = refus_du_role(str(charge.get("tool_name") or ""), _arguments(charge))
    if reponse is not None:
        print(json.dumps(reponse, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
