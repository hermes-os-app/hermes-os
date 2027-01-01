"""La vue Flotte ne déclare plus le rôle embedding « pas installé ».

Incident nommé (tour des vues, 2026-09-28) : `GET /system/models` cherchait
`qwen3-embedding-4b` dans le catalogue de la rotation llama.cpp, où il n'est
pas et ne doit pas être (G-46 : processus CPU résident à part). La Flotte
affichait « une requête de ce rôle échouera » pendant que le service
répondait. La vérité du rôle est le service, interrogé.
"""
from __future__ import annotations

import pytest

from backend.api.routes import system as system_routes

_CONFIG = {
    "roles": {
        "embedding": {"model": "qwen3-embedding-4b", "always_loaded": True},
        "standard": {"model": "absent-de-la-rotation"},
    },
    "llamacpp": {},
}


class _Snapshot:
    loaded_models: list = []


@pytest.fixture
def route(monkeypatch):
    monkeypatch.setattr(system_routes, "load_models_config", lambda: _CONFIG)

    class _Gpu:
        async def snapshot(self):
            return _Snapshot()

    async def _catalogue_rotation():
        return [{"name": "autre-modele"}]

    monkeypatch.setattr(system_routes, "get_gpu_monitor", lambda: _Gpu())
    monkeypatch.setattr(system_routes, "_modeles_ollama", _catalogue_rotation)
    return monkeypatch


async def _role(nom):
    body = await system_routes.system_models()
    return next(r for r in body["roles"] if r["role"] == nom)


@pytest.mark.asyncio
async def test_embedding_served_by_its_service_is_installed_and_loaded(route):
    route.setattr(system_routes, "_service_embedding_repond", lambda: True)
    r = await _role("embedding")
    assert r["installe"] is True and r["loaded"] is True


@pytest.mark.asyncio
async def test_embedding_service_down_is_still_reported(route):
    route.setattr(system_routes, "_service_embedding_repond", lambda: False)
    r = await _role("embedding")
    assert r["installe"] is False and r["loaded"] is False


@pytest.mark.asyncio
async def test_other_roles_still_read_the_rotation_catalogue(route):
    route.setattr(system_routes, "_service_embedding_repond", lambda: True)
    assert (await _role("standard"))["installe"] is False
