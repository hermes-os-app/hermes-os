"""Hard boundary for Hermes Agent execution tools in the ACP profile.

This module is intentionally tiny and dependency-free. It implements the
Hermes shell-hook JSON contract and fails closed on malformed input. The hook
is only installed by `config/hermes-agent-managed/config.yaml`, never
globally.

Lives under `config/hooks/` — a namespace package, no `__init__.py` — not
`backend/security/`, on purpose (2026-09-19). `backend/security/__init__.py`
eagerly imports `SecurityEngine`/`ThreatDetector`/the SQLAlchemy-backed
approval bridge; `python -m package.submodule` always runs the parent
package's `__init__` first, so `python -m backend.security.acp_tool_guard`
pulled all of that in even though this module touches none of it. Measured
live: the agent's own venv has no `sqlalchemy`, so every single
`terminal`/`process`/`execute_code` call crashed this "dependency-free"
hook with an `ImportError` before it ever read the payload — the fail-closed
second line of defense was silently absent on every invocation. See
`config/hooks/garde_workspace.py`, which already solved this the same way.
"""
from __future__ import annotations

import json
import sys

# `process_manage` is the real ACP tool_name for background-process control
# (`tools/process_registry.py` in the installed agent); `process` is kept
# for compatibility with any agent version that used the shorter name.
# Measured 2026-09-17: the matcher/BLOCKED set only listing `process` let
# `process_manage` calls through both this hook and the workspace guard's
# equivalent set unblocked, even though toolset suppression alone already
# covers it — this hook is the layer meant to hold when suppression is
# ignored, so it must actually name what it means to block.
BLOCKED = frozenset({"terminal", "process", "process_manage", "execute_code"})


def _pourquoi_pas_isole() -> str:
    try:
        import os

        from config.hooks.terminal_isole import ecart_de_l_environnement
        ecart = ecart_de_l_environnement(os.environ)
    except Exception:  # noqa: BLE001
        return ""
    return f" (terminal Docker non isolé : {ecart})" if ecart else ""


def _rouvert_par_l_isolation(tool_name: str) -> bool:
    """Le terminal, et lui seul, est rouvert quand l'agent tourne avec un
    terminal Docker isolé (`terminal_isole.py`, décision de l'opérateur du
    2026-10-01). Lu dans l'environnement de *ce* processus, hérité de
    l'agent : c'est celui que l'outil emploiera. Tout doute ferme."""
    try:
        import os

        from config.hooks.terminal_isole import OUTILS_ROUVERTS, ecart_de_l_environnement
    except Exception:  # noqa: BLE001 - module illisible : fermé
        return False
    return tool_name in OUTILS_ROUVERTS and ecart_de_l_environnement(os.environ) == ""


def _local_aegis(tool_name: str) -> bool:
    """Ce processus agent tourne-t-il au terminal local d'un projet de confiance ?
    Seulement le terminal, jamais `execute_code`. Tout doute ferme."""
    try:
        import os

        from config.hooks.terminal_isole import MODE_LOCAL_AEGIS, OUTILS_ROUVERTS, mode_du_terminal
    except Exception:  # noqa: BLE001
        return False
    return tool_name in OUTILS_ROUVERTS and mode_du_terminal(os.environ) == MODE_LOCAL_AEGIS


def _par_aegis(payload: dict) -> str | None:
    """`None` si Aegis, humain compris, a autorisé cette commande ; sinon pourquoi."""
    try:
        from config.hermes_agent_hooks.aegis_gate import evaluer

        return evaluer(payload, forcer_humain=True)
    except Exception as exc:  # noqa: BLE001 - porte illisible : fermé
        return f"Porte Aegis illisible ({type(exc).__name__}) — commande refusée par prudence"


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        sys.stderr.write("ACP execution guard: malformed hook payload\n")
        return 2

    if not isinstance(payload, dict):
        sys.stderr.write("ACP execution guard: invalid hook payload\n")
        return 2

    tool_name = str(payload.get("tool_name") or "")
    if tool_name in BLOCKED and _local_aegis(tool_name):
        # Terminal local d'un projet de confiance : chaque commande passe par
        # Aegis et attend un humain. Injoignable, illisible, refusé : bloqué.
        raison = _par_aegis(payload)
        if raison is not None:
            sys.stdout.write(json.dumps({"action": "block", "message": raison}, ensure_ascii=False))
        return 0
    if tool_name in BLOCKED and not _rouvert_par_l_isolation(tool_name):
        sys.stdout.write(json.dumps({
            "action": "block",
            "message": (
                "Refusé par Hermes OS : l'exécution locale Hermes Agent est "
                "désactivée dans le profil ACP. Utilise une capacité Hermes OS "
                "gouvernée ou un backend d'exécution réellement isolé."
                + _pourquoi_pas_isole()
            ),
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
