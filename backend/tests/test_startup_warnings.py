"""main.py's two startup diagnostics, after llama.cpp became primary.

Before this, both compared configuration against Ollama's inventory only
— `/api/tags` for installed tags, `/api/ps` for the resident one. On a
machine with no Ollama installed (this one), `_warn_if_roles_point_nowhere`
would flag every single role as pointing nowhere, and the unhandled
`httpx.ConnectError` would get swallowed by main.py's own
`except Exception: logger.debug(...)` wrapper around the call — so in
practice the check never ran here at all, silently. These tests pin that
the llama.cpp catalog is compared too, and that Ollama being unreachable
degrades to "llama.cpp catalog only", not to skipping the check.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx
import pytest

from backend import main


@dataclass
class _FakeProfile:
    tag: str
    context: int


class _FakeManager:
    def __init__(self, profile: _FakeProfile | None) -> None:
        self.current_profile = profile


def _unreachable(*_a, **_k):
    raise httpx.ConnectError("connection refused")


def test_roles_pointing_at_a_llamacpp_only_tag_are_not_flagged_missing(monkeypatch):
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: {"roles": {"standard": {"model": "gpt-oss-20b-128k"}}},
    )
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.list_catalog_tags",
        lambda: ["gpt-oss-20b-128k"],
    )
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        httpx.ConnectError("ollama absent")))

    reported: list = []
    monkeypatch.setattr(
        "backend.runtime.model_guard.report",
        lambda missing, publish=None: reported.append(list(missing)),
    )
    monkeypatch.setattr(
        "backend.runtime.model_guard.report_residency",
        lambda *a, **k: None,
    )

    main._warn_if_roles_point_nowhere()

    assert reported == [[]]  # aucun rôle manquant : le tag est catalogué llama.cpp


def test_a_role_pointing_nowhere_at_all_is_still_reported(monkeypatch):
    """Real inventory exists (another tag is catalogued) but not for this
    role's tag — distinct from an empty inventory, which the check must
    read as "couldn't compare", not "everything is missing"."""
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: {"roles": {"ghost": {"model": "nowhere-tag"}}},
    )
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.list_catalog_tags",
        lambda: ["some-other-tag"],
    )
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        httpx.ConnectError("ollama absent")))

    reported: list = []
    monkeypatch.setattr(
        "backend.runtime.model_guard.report",
        lambda missing, publish=None: reported.append([m.role for m in missing]),
    )
    monkeypatch.setattr(
        "backend.runtime.model_guard.report_residency", lambda *a, **k: None)

    main._warn_if_roles_point_nowhere()

    assert reported == [["ghost"]]


def test_a_resident_service_role_is_never_flagged_missing(monkeypatch):
    """`embedding` (config/models.yaml, G-46) is served by its own always-up
    CPU process, deliberately in neither the llama.cpp catalog (that list
    feeds the Model Picker's "force onto the shared rotation" choices, and
    this role must never join it) nor Ollama. Without this exclusion the
    check would report it "missing" on every single startup — a permanent
    false alarm, the inverse of the real gap HOS-108 introduced this module
    to catch."""
    monkeypatch.setattr(
        "backend.core.config.load_models_config",
        lambda: {"roles": {
            "standard": {"model": "gpt-oss-20b-128k"},
            "embedding": {"model": "qwen3-embedding-4b", "resident_service": True,
                          "always_loaded": True},
        }},
    )
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.list_catalog_tags",
        lambda: ["gpt-oss-20b-128k"],
    )
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        httpx.ConnectError("ollama absent")))

    reported: list = []
    residency_checked: list = []
    monkeypatch.setattr(
        "backend.runtime.model_guard.report",
        lambda missing, publish=None: reported.append([m.role for m in missing]),
    )
    monkeypatch.setattr(
        "backend.runtime.model_guard.check_residency",
        lambda roles, max_loaded: residency_checked.append(set(roles)) or [],
    )
    monkeypatch.setattr(
        "backend.runtime.model_guard.report_residency", lambda *a, **k: None)
    monkeypatch.setenv("OLLAMA_MAX_LOADED_MODELS", "1")

    main._warn_if_roles_point_nowhere()

    assert reported == [[]]
    assert residency_checked == [{"standard"}], (
        "embedding must not reach check_residency either — it is not "
        "subject to Ollama's one-resident-model eviction any more than "
        "it is subject to the tag inventory comparison"
    )


def test_context_check_reads_the_resident_llamacpp_model(monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _FakeManager(_FakeProfile(tag="gpt-oss-20b-128k", context=65536)),
    )
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        httpx.ConnectError("ollama absent")))

    checked: list = []
    monkeypatch.setattr(
        "backend.runtime.context_guard.check_served_context",
        lambda model, served, **k: checked.append((model, served)) or object(),
    )
    monkeypatch.setattr("backend.runtime.context_guard.report", lambda *a, **k: None)

    main._warn_if_context_degraded()

    assert checked == [("gpt-oss-20b-128k", 65536)]


def test_context_check_stays_silent_with_nothing_resident_anywhere(monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _FakeManager(None),
    )
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        httpx.ConnectError("ollama absent")))

    called = []
    monkeypatch.setattr(
        "backend.runtime.context_guard.check_served_context",
        lambda *a, **k: called.append(1),
    )

    main._warn_if_context_degraded()  # must not raise

    assert called == []
