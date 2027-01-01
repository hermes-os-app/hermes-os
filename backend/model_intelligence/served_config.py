"""Ce qu'Hermes sert réellement pour un modèle : runtime, poids, KV, fenêtres.

## Pourquoi

`AdaptiveRouter` « choisissait » une quantification avec
`ModelRuntimeOptimizer` — Q4_K_M, Q5_K_M, F16 — par des coefficients fixes
(Q4 ≈ 0,45 × la VRAM). Or sur cette machine la quantification n'est pas un
choix : elle est **dans le fichier GGUF** que le catalogue `llamacpp:`
désigne. Le routeur annonçait donc une quantification qui n'existait pas
sur le disque, et la décision journalisée mentait sur ce qui tournait.

Ce module répond depuis les sources de vérité qui existent déjà — le
catalogue (`llamacpp_catalog`), `resolved_backend_for`, l'empreinte GGUF
(`local_models.fingerprint`) — sans rien charger ni rien mesurer.

## Les quatre fenêtres

* **supported** — ce que les poids et le catalogue acceptent de servir
  (`context_max`). Un modèle « qui supporte 128k » ne dit rien de plus.
* **served** — ce qu'Hermes servira dans la configuration courante : le
  contexte d'agent du catalogue quand il existe, sinon le contexte par
  défaut de l'entrée.
* **required** — ce que la tâche exige (`context_budget.py`).
* **effective** — ce qui sera demandé : l'exigence, bornée par le
  supporté, jamais en dessous du servi par défaut.

`None` partout où la source ne dit rien : un tag Ollama non catalogué n'a
pas de plafond **connu**, ce qui n'est pas un plafond nul.
"""

from __future__ import annotations

import re
from typing import Any, Optional

#: Les quantifications que l'on sait lire dans un nom de GGUF. L'ordre
#: compte : IQ avant Q, K_M avant K.
_QUANT_RE = re.compile(
    r"(?<![A-Za-z0-9])(IQ\d_[A-Z]{1,3}|Q\d_K_[SML]|Q\d_K|Q\d_\d|BF16|F16|F32|MXFP4)(?![A-Za-z0-9])",
    re.IGNORECASE)


def quantization_from_filename(filename: str) -> Optional[str]:
    """`Qwen3.8-27B-IQ3_S.gguf` → `IQ3_S`. `None` si le nom ne le dit pas."""
    match = _QUANT_RE.search(filename or "")
    return match.group(1).upper() if match else None


def served_configuration(tag: str) -> dict[str, Any]:
    """La configuration servie de `tag`, champ par champ, avec sa source.

    Ne lève jamais : une entrée de catalogue illisible rend des `None`,
    et la décision dit « inconnu » plutôt que de tomber.
    """
    from backend.connectors.inference_client import resolved_backend_for
    from backend.core.config import get_settings, load_models_config

    conf: dict[str, Any] = {
        "model": tag, "runtime": None, "weights_quantization": None,
        "kv_cache": None, "supported_context": None, "served_context": None,
        "fingerprint": None, "source": "unknown",
    }
    try:
        conf["runtime"] = resolved_backend_for(get_settings(), tag)
    except Exception:
        return conf
    entry = ((load_models_config() or {}).get("llamacpp") or {}).get(tag)
    if not entry:
        conf["source"] = "ollama (non catalogué)"
        return conf
    conf["source"] = "catalogue llamacpp"
    conf["weights_quantization"] = quantization_from_filename(str(entry.get("gguf") or ""))
    conf["kv_cache"] = f"{entry.get('ctk', 'f16')}/{entry.get('ctv', 'f16')}"
    try:
        conf["supported_context"] = int(entry.get("context_max", entry["context"]))
        conf["served_context"] = int(entry.get("contexte_agent") or entry["context"])
    except (KeyError, TypeError, ValueError):
        pass
    # Ce que l'opérateur a posé depuis l'onglet Personnalisation (2026-10-14)
    # — le KV et la fenêtre que `resolve_profile` sert réellement. Lire le
    # catalogue seul faisait décider le routeur et écrire le journal des
    # décisions sur une configuration qui n'était plus celle servie.
    try:
        from backend.runtime.llamacpp_catalog import agent_context, context_ceiling
        from backend.runtime.llamacpp_overrides import get_override_store

        override = get_override_store().get(tag)
        if override is not None and (override.ctk or override.ctv):
            conf["kv_cache"] = (f"{override.ctk or entry.get('ctk', 'f16')}/"
                                f"{override.ctv or entry.get('ctv', 'f16')}")
        if override is not None and override.num_ctx:
            conf["supported_context"] = context_ceiling(tag)
            conf["served_context"] = agent_context(tag)
            conf["source"] = "catalogue llamacpp + réglage opérateur"
    except Exception:
        pass
    try:
        from backend.runtime.local_models import fingerprint

        empreinte = fingerprint(tag)
        conf["fingerprint"] = empreinte.get("digest") if empreinte else None
    except Exception:
        conf["fingerprint"] = None
    return conf


def context_windows(conf: dict[str, Any], required: Optional[int]) -> dict[str, Any]:
    """Les quatre fenêtres pour une configuration servie et une exigence."""
    supported = conf.get("supported_context")
    served = conf.get("served_context")
    effective: Optional[int] = None
    if required:
        if supported is not None:
            effective = min(int(supported), max(int(required), int(served or 0)))
        else:
            # Plafond inconnu : on demande l'exigence, et le runtime dira
            # s'il ne peut pas (`context_guard`). Pas de refus sur une
            # donnée absente.
            effective = int(required)
    elif served is not None:
        effective = int(served)
    return {
        "supported": supported, "served": served, "required": required,
        "effective": effective,
        "fits": None if (supported is None or not required) else int(supported) >= int(required),
    }


__all__ = ["context_windows", "quantization_from_filename", "served_configuration"]
