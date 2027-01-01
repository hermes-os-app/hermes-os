"""`LlamaCppClient`'s optional `profile_resolver` override.

Regression (2026-09-26): `_ensure_server` always re-resolved the model tag
against the shared `config/models.yaml` catalog via the module-level
`resolve_profile`, even when a caller had already injected its own
`LlamaServerManager` already serving that exact model — a model tag with
no shared-catalog entry (an isolated, non-shared llama-server binary, e.g.
the PrismML fork built for Bonsai2 alone, per CLAUDE.md's isolation rule)
could never be called at all, because `chat_events` raised
`LlamaCppCatalogError` before ever making an HTTP request. Default
behaviour (no override given) must stay byte-for-byte identical to every
existing production call site.
"""
from __future__ import annotations

from backend.connectors import llamacpp_client as llamacpp_client_module
from backend.connectors.llamacpp_client import LlamaCppClient
from backend.runtime.llamacpp_catalog import LlamaCppCatalogError


class _StubManager:
    """A manager whose `ensure` always succeeds and exposes a fixed
    base_url — no real subprocess."""

    def __init__(self) -> None:
        self.ensured_with = None

    async def ensure(self, profile):
        self.ensured_with = profile
        return True

    @property
    def base_url(self) -> str:
        return "http://127.0.0.1:8091"


async def test_default_resolver_is_the_shared_catalog(monkeypatch):
    """No override given: must still be the module-level resolve_profile,
    so every existing production call site is untouched by this change."""
    manager = _StubManager()
    calls = []

    def _fake_resolve(model, num_ctx):
        calls.append((model, num_ctx))
        raise LlamaCppCatalogError(f"{model!r} not in catalog")

    # Patched before construction: LlamaCppClient.__init__ resolves the
    # default eagerly (`profile_resolver or resolve_profile`), same as
    # every other production call site does at import/construction time.
    monkeypatch.setattr(llamacpp_client_module, "resolve_profile", _fake_resolve)
    client = LlamaCppClient(manager=manager)

    try:
        await client._ensure_server("some-tag", 8192)
    except LlamaCppCatalogError:
        pass
    else:
        raise AssertionError("expected the shared catalog to be consulted and raise")
    assert calls == [("some-tag", 8192)]


async def test_injected_resolver_bypasses_the_shared_catalog(monkeypatch):
    """A tag with no shared-catalog entry must still be servable when the
    caller supplies its own resolver pointed at an isolated server."""
    manager = _StubManager()
    sentinel_profile = object()

    def _isolated_resolver(model, num_ctx):
        assert model == "bonsai2-27b"
        return sentinel_profile

    client = LlamaCppClient(manager=manager, profile_resolver=_isolated_resolver)

    base_url = await client._ensure_server("bonsai2-27b", 131072)

    assert base_url == "http://127.0.0.1:8091"
    assert manager.ensured_with is sentinel_profile
