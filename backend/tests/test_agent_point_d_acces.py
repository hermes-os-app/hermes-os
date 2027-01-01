"""Hermes Agent trouve son modèle chez Hermes OS, jamais ailleurs.

Incident (2026-09-29) : sur Omarchy, aucun chemin de mission n'atteignait
un modèle local. Le mode jetable visait `127.0.0.1:11434/v1` (Ollama, absent
de la machine) ; le harnais ACP se construisait sur `~/.hermes/config.yaml`
— provider `auto`, OpenRouter — et `session/set_model` gardait l'endpoint :
AuthError sans clé, et avec une clé un tag local serait parti au cloud.
Rien ne démarrait non plus llama-server sur le profil de la tâche : l'agent
appelle `/v1` lui-même, sans passer par `LlamaCppClient.chat_events`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import yaml

from backend.connectors.llamacpp_client import LlamaCppClient
from backend.core.config import Settings
from backend.runtime.execution_lease import ExecutionLease, porter

RACINE = Path(__file__).resolve().parents[2]


class _Gestionnaire:
    base_url = "http://127.0.0.1:8090"

    def __init__(self) -> None:
        self.profils: list[object] = []

    async def ensure(self, profile: object) -> None:
        self.profils.append(profile)


def _client(gestionnaire: _Gestionnaire, vus: list[tuple[str, object]]) -> LlamaCppClient:
    def resoudre(tag: str, num_ctx: object) -> tuple[str, object]:
        vus.append((tag, num_ctx))
        return (tag, num_ctx)

    return LlamaCppClient(manager=gestionnaire, profile_resolver=resoudre)


def test_servir_demarre_le_profil_et_rend_l_endpoint_v1() -> None:
    gestionnaire, vus = _Gestionnaire(), []
    client = _client(gestionnaire, vus)

    url = asyncio.run(client.servir("ornith-1.5-9b-mtp-192k"))

    assert url == "http://127.0.0.1:8090/v1"
    assert gestionnaire.profils == [("ornith-1.5-9b-mtp-192k", None)]
    asyncio.run(client.aclose())


def test_servir_prend_la_fenetre_du_bail_porte_pas_celle_de_l_appelant() -> None:
    """Une autre fenêtre serait un autre profil : sous le bail de la
    mission, une bascule que la garde refuserait."""
    gestionnaire, vus = _Gestionnaire(), []
    client = _client(gestionnaire, vus)
    bail = ExecutionLease(lease_id="m1", source="mission", model="ornith",
                          runtime_id="llamacpp", num_ctx=8192,
                          served_context=196608)

    asyncio.run(porter(bail, client.servir("ornith", 8192)))

    assert vus == [("ornith", 196608)]
    asyncio.run(client.aclose())


def test_la_surcouche_gouvernee_impose_le_llama_server_local() -> None:
    config = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml").read_text())
    modele = config["model"]

    assert modele["provider"] == "custom"
    assert "openrouter" not in modele["base_url"]
    assert modele["base_url"] == (
        f"http://127.0.0.1:{Settings.model_fields['llamacpp_port'].default}/v1")


def test_le_harnais_acp_recoit_l_endpoint_des_reglages(monkeypatch) -> None:
    from backend.ral.adapters import hermes_agent_acp

    class _Reglages:
        llamacpp_host = "127.0.0.1"
        llamacpp_port = 8123

    monkeypatch.setattr("backend.core.config.get_settings", lambda: _Reglages())

    assert hermes_agent_acp._point_d_acces_local() == "http://127.0.0.1:8123/v1"


def test_l_executeur_sert_le_modele_avant_l_agent(monkeypatch) -> None:
    from backend.execution.task_executor import RealTaskExecutor

    appels: list[tuple[str, object]] = []

    async def servir(self, model, num_ctx=None):
        appels.append((model, num_ctx))
        return "http://127.0.0.1:8090/v1"

    monkeypatch.setattr(LlamaCppClient, "servir", servir)
    executeur = RealTaskExecutor.__new__(RealTaskExecutor)
    executeur._timeout_s = 5.0

    monkeypatch.setattr(RealTaskExecutor, "_backend_id_for", lambda self, m: "llamacpp")
    assert asyncio.run(executeur._servir_pour_l_agent("ornith", None)) == {
        "provider": "custom", "base_url": "http://127.0.0.1:8090/v1"}
    assert appels == [("ornith", None)]

    monkeypatch.setattr(RealTaskExecutor, "_backend_id_for", lambda self, m: "ollama")
    assert asyncio.run(executeur._servir_pour_l_agent("qwen3:8b", None)) == {}
    assert len(appels) == 1
