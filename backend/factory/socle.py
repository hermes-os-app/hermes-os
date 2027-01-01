"""Ce que l'agent met dans une fenêtre avant la première ligne du rôle : son socle.

Rejeu fact_5fc1b42e3c38 (2026-10-22) : UI_REVIEW a débordé une fenêtre de 65 536 en 7 messages. Hermes OS
bornait le prompt du rôle à 40 % du plafond du profil, sans rien savoir de ce que l'agent y ajoute : ses
instructions système (31 825 caractères) et les schémas de ses outils (41 957 caractères avant
`profil_pour_role`). Ce module les **mesure** — jamais une constante — pour que le budget du prompt se
calcule contre la fenêtre réellement chargée, et que la part du socle se lise dans la trace du rôle.

Une mesure manquée est dite (`mesure: False`) et remplacée par la dernière valeur connue : un budget
trop prudent coûte un segment facultatif, un budget optimiste coûte un tour sans verdict.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.factory.socle")

#: Caractères par jeton (français, mesuré : `factory/contexte.py`).
CARACTERES_PAR_JETON = 3.0
#: Dernières valeurs mesurées (2026-10-22), employées quand la mesure échoue.
SYSTEME_CONNU = 31_825
SCHEMAS_CONNUS = 21_000

_SCRIPT = r"""
import json
from hermes_cli.config import load_config
from model_tools import get_tool_definitions
c = load_config()
defs = get_tool_definitions(enabled_toolsets=None, disabled_toolsets=c["agent"]["disabled_toolsets"], quiet_mode=True)
print(json.dumps({"outils": len(defs), "caracteres": sum(len(json.dumps(t)) for t in defs)}))
"""


def _state_db() -> Path:
    return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / "state.db"


def systeme_caracteres() -> tuple[int, bool]:
    """La taille des instructions système de la dernière session ACP de l'agent, et si elle est mesurée."""
    try:
        base = sqlite3.connect(f"file:{_state_db()}?mode=ro", uri=True, timeout=2)
        try:
            ligne = base.execute(
                "select length(p.prompt) from sessions s join system_prompts p on p.hash = s.system_prompt_hash "
                "where s.source = 'acp' order by s.started_at desc limit 1").fetchone()
        finally:
            base.close()
        if ligne and ligne[0]:
            return int(ligne[0]), True
    except Exception:  # noqa: BLE001 — base absente ou verrouillée : la dernière valeur connue
        logger.debug("instructions système non mesurées", exc_info=True)
    return SYSTEME_CONNU, False


@lru_cache(maxsize=32)
def _schemas(toolsets: tuple[str, ...]) -> tuple[int, bool]:
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig
    from backend.ral.adapters.lanceur_agent import profil_pour_role
    from backend.security.sous_processus import environnement_minimal

    try:
        cfg = HermesAgentCliConfig(model="mesure")
        # Environnement minimal, jamais celui du parent : l'interpréteur de l'agent importe ses modules, et HOS-218 a
        # mesuré qu'un agent qui hérite de tout l'environnement le recrache.
        env = environnement_minimal({"HERMES_MANAGED_DIR": profil_pour_role(toolsets),
                                     **({"HERMES_HOME": os.environ["HERMES_HOME"]} if os.environ.get("HERMES_HOME") else {})})
        sortie = subprocess.run([cfg.python_exe, "-c", _SCRIPT], cwd=cfg.agent_root, env=env,
                                capture_output=True, text=True, timeout=60, check=True, encoding="utf-8", errors="replace").stdout
        return int(json.loads(sortie.strip().splitlines()[-1])["caracteres"]), True
    except Exception:  # noqa: BLE001
        logger.warning("schémas d'outils non mesurés pour %s", ",".join(toolsets), exc_info=True)
        return SCHEMAS_CONNUS, False


def socle_du_role(toolsets: tuple[str, ...]) -> dict[str, Any]:
    """`{"jetons", "systeme", "schemas", "mesure"}` : ce que la fenêtre porte déjà avant le prompt du rôle."""
    systeme, mesure_s = systeme_caracteres()
    schemas, mesure_o = _schemas(tuple(toolsets))
    return {"jetons": int((systeme + schemas) / CARACTERES_PAR_JETON), "systeme": systeme,
            "schemas": schemas, "mesure": mesure_s and mesure_o}
