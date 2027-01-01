"""Où Hermes Agent compacte son contexte, demandé à son propre code.

La jauge du chat alertait à 85 % et proposait `/compact` ; l'agent avait
déjà compacté de lui-même à 75 % (147 456 jetons sur 196 608, journal de
l'agent du 2026-10-08). Deux seuils qui s'ignorent : l'alerte arrivait
après coup, ou jamais.

Le seuil effectif n'est pas le `compression.threshold` de la
configuration (0,5 ici) : l'agent le relève à 75 % sous 512k de fenêtre,
le borne par la fenêtre utile, et accepte des seuils par modèle
(`agent/context_compressor.py`). Recopier cette dérivation, c'est la
voir diverger à la prochaine mise à jour de l'agent ; on la demande donc
à l'agent lui-même, dans son interpréteur — jamais `sys.executable`
(CLAUDE.md, « Environnements Python »).
"""
from __future__ import annotations

import json
import logging
import subprocess
from functools import lru_cache
from typing import Any, Optional

logger = logging.getLogger("hermes_os.conversation.compaction")

_SCRIPT = r"""
import json, sys
from pathlib import Path
try:
    import yaml
except ModuleNotFoundError:  # une installation neuve de l'agent n'a plus PyYAML
    import hermes_yaml as yaml
from agent.context_compressor import ContextCompressor as C, resolve_model_threshold
modele, fenetre = sys.argv[1], int(sys.argv[2])
reglages = Path(sys.argv[3]) / "config.yaml"  # absent d'une installation neuve : l'agent prend alors ses valeurs par défaut
cfg = ((yaml.safe_load(reglages.read_text(encoding="utf-8")) if reglages.exists() else None) or {}).get("compression") or {}
if cfg.get("enabled") is False:
    print(json.dumps({"actif": False})); raise SystemExit
base = resolve_model_threshold(modele, cfg.get("model_thresholds") or {}, float(cfg.get("threshold", 0.5)), "custom")
pct = C._effective_threshold_percent(fenetre, base)
print(json.dumps({"actif": True, "pourcentage": pct, "jetons": C._compute_threshold_tokens(fenetre, pct, None)}))
"""


@lru_cache(maxsize=64)
def seuil_agent(modele: str, fenetre: int) -> Optional[dict[str, Any]]:
    """`{"jetons", "pourcentage", "source"}` où l'agent compactera pour ce
    modèle et cette fenêtre ; `None` si l'agent ne répond pas ou compacte
    pas — l'interface retombe alors sur ses seuils fixes, sans prétendre
    savoir."""
    if not modele or fenetre <= 0:
        return None
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    cfg = HermesAgentCliConfig(model=modele)
    try:
        sortie = subprocess.run(
            [cfg.python_exe, "-c", _SCRIPT, modele, str(fenetre), cfg.hermes_home],
            cwd=cfg.agent_root, capture_output=True, text=True, timeout=30, check=True, encoding="utf-8", errors="replace").stdout
        brut = json.loads(sortie.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001 - sans réponse, on ne prétend pas savoir
        logger.info("seuil de compaction de l'agent illisible pour %s", modele, exc_info=True)
        return None
    if not brut.get("actif"):
        return None
    return {"jetons": int(brut["jetons"]), "pourcentage": float(brut["pourcentage"]),
            "source": "Hermes Agent, calculé par son propre code"}
