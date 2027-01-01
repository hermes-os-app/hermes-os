"""What config/models.yaml declares about reasoning must match each model's
own chat template (2026-09-26).

Until then only Qwen3.8-27B declared anything, so the Assistant's Model
Picker offered no reasoning control for Ornith or LFM2.5 — both reason, one
with an on/off switch, one on its own. Declarations are checked against the
GGUF on disk: a template is the model's contract with llama-server, and it
can change with a re-download while a hand-written list would not.
Skipped for a GGUF that isn't on this machine.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.core.config import get_settings, load_models_config
from backend.runtime.gguf_metadata import chat_template, thinking_control, validated_efforts


def _catalogued() -> list[tuple[str, dict, Path]]:
    cat = load_models_config().get("llamacpp") or {}
    out = []
    for tag, entry in cat.items():
        # Un pack Strata (Inkling SQ-15, 2026-11-27) n'est pas un GGUF : son gabarit vit dans le tokenizer du pack, que
        # ce lecteur de métadonnées GGUF ne sait pas lire.
        if entry.get("available") is False or not str(entry.get("gguf", "")).endswith(".gguf"):
            continue
        path = Path(entry.get("gguf_dir") or get_settings().llamacpp_gguf_dir).expanduser() / entry["gguf"]
        out.append((tag, entry, path))
    return out


@pytest.mark.parametrize("tag,entry,path", _catalogued(), ids=[t for t, _, _ in _catalogued()])
def test_thinking_control_matches_the_template(tag, entry, path):
    if not path.exists():
        pytest.skip(f"{path} absent on this machine")
    assert entry.get("thinking_control") == thinking_control(chat_template(path)), (
        f"{tag}: declared {entry.get('thinking_control')!r}, template says "
        f"{thinking_control(chat_template(path))!r}")


@pytest.mark.parametrize("tag,entry,path", _catalogued(), ids=[t for t, _, _ in _catalogued()])
def test_declared_efforts_are_accepted_by_the_template(tag, entry, path):
    """A template that validates its levels must accept every declared one
    — Qwen3.8-27B IQ3 answers HTTP 500 to "high"."""
    if not path.exists():
        pytest.skip(f"{path} absent on this machine")
    declared = entry.get("reasoning_efforts")
    accepted = validated_efforts(chat_template(path))
    if declared and accepted is not None:
        assert set(declared) <= set(accepted), f"{tag}: {declared} vs template {accepted}"
    if declared:
        assert entry.get("thinking_control") != "none", f"{tag}: efforts on a model that cannot reason"


def test_every_installed_tag_declares_its_capabilities():
    for tag, entry, path in _catalogued():
        if path.exists():
            assert entry.get("thinking_control") in {"switch", "model", "none"}, tag
            # `device: none` : servi par le processeur seul, son zéro est voulu. Partout ailleurs, zéro veut dire « jamais mesuré ».
            sur_processeur = entry.get("device") == "none" and entry.get("vram_gb") == 0
            assert entry.get("vram_gb") or sur_processeur, f"{tag}: no measured VRAM at its window"
