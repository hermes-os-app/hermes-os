"""What Ollama gave for free that llama.cpp has no endpoint for.

Listing installed/loaded models and unloading one are already unified by
`backend.connectors.inference_client.LocalInferenceClient` (it just calls
the right backend's client). This module covers the two things that
aren't a client call at all, because llama.cpp has no server-side
endpoint that answers them:

- a per-model **fingerprint** — Ollama's ``/api/tags`` digest, used by
  ``agentic_probe`` to tell "this tag now serves different weights" from
  "unchanged" (G-15 in CLAUDE.md);
- **declared capabilities** — Ollama's ``/api/show`` "capabilities" list
  and ``model_info``, used by ``_agentic_capable_cached`` to decide
  whether a model can even attempt tool use before anything is measured.

Both answers come from ``config/models.yaml``'s ``llamacpp:`` catalog and
the GGUF file itself, because that catalog *is* the declaration for this
backend: unlike Ollama's pull-anything catalog — where CLAUDE.md notes an
embedding model can claim "tools" same as a real chat model — every tag
here was hand-picked for a specific role by a human editing the file.
Catalog membership is already a stronger signal than Ollama's own
"capabilities" field, not a weaker one standing in for it.

Neither function guesses for an uncatalogued tag: both return ``None``,
so a caller falls through to whatever it does for "not this backend's
model" (in practice: ask Ollama instead) rather than being told a false
capability.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Optional


def fingerprint(tag: str) -> Optional[dict[str, Any]]:
    """``{"digest", "num_ctx"}`` for a llama.cpp-catalogued tag, or None.

    The digest hashes the GGUF's (path, size, mtime) rather than its
    content — hashing a 10+ GiB file on every check would make this
    slower than the model load it is meant to guard against redoing.
    Path, size and mtime already change under exactly the two conditions
    G-15 names: the file is swapped for different weights, or replaced
    with a rebuild. ``num_ctx`` is the role's configured context, the
    same axis Ollama's Modelfile ``PARAMETER num_ctx`` fingerprinted.
    """
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    try:
        profile = resolve_profile(tag, None)
    except LlamaCppCatalogError:
        return None
    try:
        stat = Path(profile.model_path).stat()
    except OSError:
        return None
    basis = f"{profile.model_path}:{stat.st_size}:{stat.st_mtime_ns}"
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()
    return {"digest": digest, "num_ctx": profile.context}


def capabilities(tag: str) -> Optional[dict[str, Any]]:
    """Declared capabilities for a llama.cpp-catalogued tag, or None if
    ``tag`` has no entry there (not this backend's model to answer for).

    ``declares_tools``/``chat_capable`` are True for every catalogued tag
    — see the module docstring for why catalog membership already answers
    this more reliably than an API call would. ``vision`` reflects
    whether the catalog entry configures an mmproj (multimodal) file.
    """
    from backend.core.config import load_models_config
    from backend.model_intelligence.model_intelligence_models import (  # noqa: SLF001
        _infer_parameters_b,
    )
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    entry = (load_models_config().get("llamacpp") or {}).get(tag)
    if entry is None or entry.get("available") is False:
        return None
    try:
        profile = resolve_profile(tag, None)
    except LlamaCppCatalogError:
        return None
    supported_context = int(entry.get("context_max") or entry.get("context") or 0) or None
    return {
        "declares_tools": True,
        "chat_capable": True,
        "vision": profile.mmproj_path is not None,
        "parameters_b": _infer_parameters_b(tag),
        "supported_context": supported_context,
    }
