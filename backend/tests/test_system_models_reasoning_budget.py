"""`GET /system/models` exposes `reasoning_budget_tokens`/
`reasoning_budget_max` per role (volet frontend, chantier llama.cpp,
2026-09-26) — the Model Picker's numeric budget control reads these
rather than inventing a bound."""
from __future__ import annotations

import pytest

from backend.api.routes import system as system_routes

_CONFIG = {
    "roles": {
        "reasoning": {"model": "qwen3.8-27b-iq3s-64k", "tier": "quality",
                      "num_ctx": 65536, "reasoning_effort": "low",
                      "reasoning_budget_tokens": 900},
        "standard": {"model": "gpt-oss-20b-128k", "tier": "standard",
                     "num_ctx": 65536},
    },
    "llamacpp": {},
}


class _Snapshot:
    loaded_models: list = []

    def to_dict(self):
        return {}


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    monkeypatch.setattr(system_routes, "load_models_config", lambda: _CONFIG)

    class _FakeGpuMonitor:
        async def snapshot(self):
            return _Snapshot()

    monkeypatch.setattr(system_routes, "get_gpu_monitor", lambda: _FakeGpuMonitor())
    monkeypatch.setattr(system_routes, "_modeles_ollama", _fake_modeles_ollama)


async def _fake_modeles_ollama():
    return []


@pytest.mark.asyncio
async def test_un_role_avec_budget_declare_expose_sa_borne():
    body = await system_routes.system_models()
    reasoning = next(r for r in body["roles"] if r["role"] == "reasoning")

    assert reasoning["reasoning_budget_tokens"] == 900
    assert reasoning["reasoning_budget_max"] == 65536


@pytest.mark.asyncio
async def test_un_role_sans_budget_declare_n_a_pas_de_borne_inventee():
    body = await system_routes.system_models()
    standard = next(r for r in body["roles"] if r["role"] == "standard")

    assert standard["reasoning_budget_tokens"] is None
    assert standard["reasoning_budget_max"] is None
