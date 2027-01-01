"""runtime/local_models.py: fingerprint and declared capabilities for a
llama.cpp-catalogued tag, the two things Ollama's `/api/tags` digest and
`/api/show` capabilities gave for free that llama.cpp has no endpoint
for. Both must answer None for a tag this backend doesn't serve — a
guessed "yes" here would wrongly promote (capabilities) or wrongly
invalidate a stored probe verdict (fingerprint) for a model that never
ran on llama.cpp at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from backend.runtime import local_models
from backend.runtime.llamacpp_catalog import LlamaCppCatalogError

_TAG = "gpt-oss-20b-128k"


@dataclass(frozen=True)
class _FakeProfile:
    tag: str
    model_path: str
    context: int
    mmproj_path: str | None = None


@pytest.fixture
def _gguf(tmp_path: Path) -> Path:
    path = tmp_path / "model.gguf"
    path.write_bytes(b"fake weights")
    return path


def _resolver(profile: _FakeProfile, known_tag: str = _TAG):
    def _resolve(tag: str, num_ctx: int | None):
        if tag != known_tag:
            raise LlamaCppCatalogError(f"{tag!r} not catalogued")
        return profile

    return _resolve


# ── fingerprint ──────────────────────────────────────────────────────

def test_fingerprint_returns_digest_and_num_ctx_for_a_catalogued_tag(monkeypatch, _gguf):
    profile = _FakeProfile(tag=_TAG, model_path=str(_gguf), context=65536)
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile", _resolver(profile))

    result = local_models.fingerprint(_TAG)

    assert result is not None
    assert result["num_ctx"] == 65536
    assert isinstance(result["digest"], str) and len(result["digest"]) == 64


def test_fingerprint_changes_when_the_gguf_is_replaced(monkeypatch, tmp_path):
    """The whole point (G-15): a verdict measured against old weights must
    not answer for new weights under the same tag."""
    path = tmp_path / "model.gguf"
    path.write_bytes(b"weights v1")
    profile = _FakeProfile(tag=_TAG, model_path=str(path), context=65536)
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile", _resolver(profile))
    before = local_models.fingerprint(_TAG)

    path.write_bytes(b"weights v2, a different size")
    after = local_models.fingerprint(_TAG)

    assert before is not None and after is not None
    assert before["digest"] != after["digest"]


def test_fingerprint_is_none_for_an_uncatalogued_tag(monkeypatch, _gguf):
    profile = _FakeProfile(tag=_TAG, model_path=str(_gguf), context=65536)
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile", _resolver(profile))

    assert local_models.fingerprint("some-ollama-only-tag") is None


def test_fingerprint_is_none_when_the_gguf_is_missing(monkeypatch, tmp_path):
    profile = _FakeProfile(tag=_TAG, model_path=str(tmp_path / "missing.gguf"), context=65536)
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile", _resolver(profile))

    assert local_models.fingerprint(_TAG) is None


# ── capabilities ─────────────────────────────────────────────────────

def _catalog(entry: dict, tag: str = _TAG) -> dict:
    return {"llamacpp": {tag: entry}}


def test_capabilities_declares_tools_and_chat_for_a_catalogued_tag(monkeypatch, _gguf):
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: _catalog({"available": True, "context": 65536, "context_max": 131072}))
    profile = _FakeProfile(tag=_TAG, model_path=str(_gguf), context=65536, mmproj_path=None)
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile", _resolver(profile))

    caps = local_models.capabilities(_TAG)

    assert caps == {
        "declares_tools": True, "chat_capable": True, "vision": False,
        "parameters_b": 20.0, "supported_context": 131072,
    }


def test_capabilities_reports_vision_when_mmproj_is_configured(monkeypatch, _gguf):
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: _catalog({"available": True, "context": 65536, "context_max": 77824},
                          tag="qwen3-vl-4b-64k"))
    profile = _FakeProfile(tag="qwen3-vl-4b-64k", model_path=str(_gguf), context=65536,
                           mmproj_path="/models/mmproj.gguf")
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.resolve_profile",
        _resolver(profile, known_tag="qwen3-vl-4b-64k"))

    caps = local_models.capabilities("qwen3-vl-4b-64k")

    assert caps is not None
    assert caps["vision"] is True


def test_capabilities_is_none_for_an_uncatalogued_tag(monkeypatch):
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: _catalog({"available": True, "context": 65536}))

    assert local_models.capabilities("some-ollama-only-tag") is None


def test_capabilities_is_none_for_an_unavailable_entry(monkeypatch):
    """`available: false` (no GGUF on this machine) must answer None, the
    same as no entry at all — never a fabricated "yes"."""
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: _catalog({"available": False, "context": 65536}))

    assert local_models.capabilities(_TAG) is None
