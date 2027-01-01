"""Tests for HOS-072 — GET /runtime/resources/loaded-models and
POST /runtime/resources/unload.

Real signal for "what's actually resident right now" (Ollama's own
/api/ps), and a real action to free a model's VRAM immediately — the
backend for the Runtime Center's "décharger un modèle" action. Fully
hermetic: OllamaClient itself is monkeypatched with a fake, no real
Ollama server needed.
"""
from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.connectors.ollama_client as ollama_client_module
import backend.runtime.resources.routes as resources_routes
from backend.connectors.ollama_client import OllamaUnavailableError
from backend.runtime.resources.resource_manager import ResourceManager


@pytest.fixture(autouse=True)
def _pin_ollama_backend(monkeypatch: pytest.MonkeyPatch):
    """This file mocks `OllamaClient` directly and asserts Ollama-specific
    behavior (a real Ollama failure must report success=False, never a
    fabricated empty success) — it needs `local_inference_backend="ollama"`
    forced so `build_inference_client()` actually returns (a route to) the
    patched class instead of `LocalInferenceClient`, whose llama.cpp-primary
    routing would otherwise try llama.cpp first and treat an unreachable
    Ollama as an optional, silently-skipped fallback rather than a failure
    (see backend/tests/conftest.py's own `_local_backend_is_ollama_by_default`,
    which pins the same thing for backend/tests/ — this directory has no
    such conftest, so tests here that want Ollama specifically pin it
    themselves, same as that fixture's docstring already says any such
    test should)."""
    from backend.core.config import get_settings

    monkeypatch.setenv("LOCAL_INFERENCE_BACKEND", "ollama")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _FakeOllamaClient:
    def __init__(self, base_url: str, *, timeout: float = 10.0, **_: Any) -> None:
        self.base_url = base_url
        self.closed = False
        self.unload_calls: list[str] = []

    async def list_running_models(self) -> list[dict[str, Any]]:
        return [
            {"name": "qwen3.5:9b", "size": 5_721_139_200, "size_vram": 5_721_139_200,
             "expires_at": "2026-01-01T00:05:00Z"},
        ]

    async def unload_model(self, model: str) -> None:
        self.unload_calls.append(model)

    async def aclose(self) -> None:
        self.closed = True


class _UnreachableOllamaClient(_FakeOllamaClient):
    async def list_running_models(self) -> list[dict[str, Any]]:
        raise OllamaUnavailableError("Ollama is not running")

    async def unload_model(self, model: str) -> None:
        raise OllamaUnavailableError("Ollama is not running")


@pytest.fixture
def app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(resources_routes.create_resource_routes(ResourceManager()))
    return test_app


class TestLoadedModels:
    def test_returns_real_resident_models(self, app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(ollama_client_module, "OllamaClient", _FakeOllamaClient)
        with TestClient(app) as client:
            response = client.get("/runtime/resources/loaded-models")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["models"] == [{
            "name": "qwen3.5:9b",
            "size_bytes": 5_721_139_200,
            "size_vram_bytes": 5_721_139_200,
            "expires_at": "2026-01-01T00:05:00Z",
        }]

    def test_unreachable_ollama_reports_failure_not_fabricated_empty_success(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(ollama_client_module, "OllamaClient", _UnreachableOllamaClient)
        with TestClient(app) as client:
            response = client.get("/runtime/resources/loaded-models")
        data = response.json()
        assert data["success"] is False
        assert data["models"] == []


class TestUnloadModel:
    def test_unloads_the_named_model(self, app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict = {}

        class _Capturing(_FakeOllamaClient):
            async def unload_model(self, model: str) -> None:
                captured["model"] = model

        monkeypatch.setattr(ollama_client_module, "OllamaClient", _Capturing)
        with TestClient(app) as client:
            response = client.post("/runtime/resources/unload", json={"model": "qwen3.5:9b"})
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["model"] == "qwen3.5:9b"
        assert captured["model"] == "qwen3.5:9b"

    def test_missing_model_is_rejected_without_a_call(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(ollama_client_module, "OllamaClient", _FakeOllamaClient)
        with TestClient(app) as client:
            response = client.post("/runtime/resources/unload", json={})
        data = response.json()
        assert data["success"] is False

    def test_unreachable_ollama_reports_failure(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(ollama_client_module, "OllamaClient", _UnreachableOllamaClient)
        with TestClient(app) as client:
            response = client.post("/runtime/resources/unload", json={"model": "qwen3.5:9b"})
        data = response.json()
        assert data["success"] is False


def test_les_modeles_de_jarvis_comptent_comme_charges(monkeypatch: pytest.MonkeyPatch):
    """2026-12-23 : « Modèle : aucun » sous une jauge à 11,3 Gio, parce que la route ne lisait que le port 8090."""
    from types import SimpleNamespace

    from backend.runtime import llamacpp_server as serveurs

    monkeypatch.setattr(serveurs, "_manager_cerveau",
                        SimpleNamespace(current_profile=SimpleNamespace(tag="bonsai-jarvis")))
    monkeypatch.setattr(serveurs, "_manager_voix", SimpleNamespace(current_profile=None))
    noms = [(m["name"], m["usage"]) for m in resources_routes._modeles_de_jarvis()]
    assert noms == [("bonsai-jarvis", "jarvis")]


def test_lire_les_modeles_de_jarvis_ne_cree_aucun_gerant(monkeypatch: pytest.MonkeyPatch):
    from backend.runtime import llamacpp_server as serveurs

    monkeypatch.setattr(serveurs, "_manager_cerveau", None)
    monkeypatch.setattr(serveurs, "_manager_voix", None)
    assert resources_routes._modeles_de_jarvis() == []
    assert serveurs._manager_cerveau is None
