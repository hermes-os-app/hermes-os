"""Chaque modèle est appelé avec les réglages de son éditeur, quelle que soit la fonction (audit du 2026-12-28).

Le catalogue portait les bonnes valeurs ; le chat les écrasait, et la limite de réflexion de Gyro venait d'un modèle supprimé."""
from __future__ import annotations

import json

import httpx
import pytest

from backend.core.config import load_models_config
from backend.runtime import reglages_modele as rm

BONSAI = "bonsai2.5-27b-mtp-196k"
GYRO = "qwen3.8-flash-gyro-s-131k"
CLOUD = "fournisseur/modele-du-cloud"


def _catalogue() -> dict:
    return load_models_config()["llamacpp"]


def test_le_chat_n_impose_plus_sa_temperature_a_un_modele_qui_a_sa_fiche() -> None:
    params = {"temperature": 0.6, "top_p": 0.95}
    assert rm.echantillonnage(BONSAI, params) == {"temperature": None, "top_p": None}
    assert rm.echantillonnage(GYRO, params) == {"temperature": None, "top_p": None}   # lanceur Strata
    assert rm.echantillonnage(CLOUD, params) == params


def test_chaque_effort_du_catalogue_existe_pour_ce_modele() -> None:
    """« high » vaut un HTTP 500 à un gabarit qui ne connaît que low, medium et xhigh."""
    vus = 0
    for tag, entree in _catalogue().items():
        for usage in (entree.get("reflexion") or {}):
            effort, budget = rm.reflexion(entree, usage)
            assert usage in (rm.DIRECT, rm.AGENT), tag
            # Un modèle à simple interrupteur n'a pas de niveaux : il ne porte alors qu'une limite, jamais un effort.
            assert effort in entree.get("reasoning_efforts", [None]), f"{tag} {usage}"
            assert budget and budget >= 8_000, f"{tag} {usage}"
            vus += 1
    assert vus >= 20


def test_la_limite_de_reflexion_suit_le_modele_et_non_le_role() -> None:
    """Gyro était coupé à 900 et 1 800 jetons, mesurés sur le 27B supprimé le 2026-11-27."""
    config = {"modele-a": {"reflexion": {"direct": {"effort": "high", "budget": 32000}, "agent": {"effort": "low", "budget": 8000}}}}
    roles = rm.completer_roles({"reasoning": {"model": "modele-a"}, "code_agentic": {"model": "modele-a"}, "ocr": {"model": "b"},
                                "security": {"model": "modele-a", "reasoning_budget_tokens": 500}}, config)
    assert roles["reasoning"]["reasoning_budget_tokens"] == 32000
    assert (roles["code_agentic"]["reasoning_effort"], roles["code_agentic"]["reasoning_budget_tokens"]) == ("low", 8000)
    assert "reasoning_budget_tokens" not in roles["ocr"]
    assert roles["security"]["reasoning_budget_tokens"] == 500   # écrit sur le rôle : il l'emporte


def test_un_modele_en_mission_n_herite_plus_de_la_limite_du_code() -> None:
    from backend.execution.reglages_executeur import _reglage_agentique

    assert _reglage_agentique("mistral-5-nano-compact-262k") == {"reasoning_effort": "high", "reasoning_budget_tokens": 8000}


def test_reflexion_coupee_la_requete_de_l_agent_prend_l_autre_reglage_de_la_fiche() -> None:
    from backend.runtime.relais_agent import appliquer_reglage

    corps = appliquer_reglage({"model": BONSAI, "messages": [], "top_p": 0.5}, {"think": False, "reasoning_effort": "xhigh"})
    assert corps["temperature"] == 0.7 and corps["presence_penalty"] == 1.5
    assert corps["top_p"] == 0.5             # demandé par l'agent : il l'emporte
    assert "reasoning_effort" not in corps   # un niveau à côté d'une réflexion coupée se contredit
    assert "temperature" not in appliquer_reglage({"model": BONSAI, "messages": []}, {"think": True})


def test_une_sortie_a_schema_ne_punit_pas_ses_cles_repetees() -> None:
    assert "presence_penalty" in rm.sans_reflexion(BONSAI)
    assert "presence_penalty" not in rm.sans_reflexion(BONSAI, contraint=True)


@pytest.mark.parametrize("think,temperature,attendu", [(False, None, 0.7), (True, None, None), (False, 0.0, 0.0)])
def test_le_client_direct_envoie_le_reglage_sans_reflexion(monkeypatch, think, temperature, attendu) -> None:
    import asyncio

    from backend.connectors.llamacpp_client import LlamaCppClient

    vus: list[dict] = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        vus.append(json.loads(requete.content))
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: vrai(transport=httpx.MockTransport(repondre)))
    client = LlamaCppClient(manager=object())

    async def serveur(*_a, **_k):
        return "http://127.0.0.1:1"

    monkeypatch.setattr(client, "_ensure_server", serveur)

    async def lire() -> None:
        async for _ in client.chat_events(BONSAI, [{"role": "user", "content": "x"}], think=think, temperature=temperature):
            pass

    asyncio.run(lire())
    assert vus[0].get("temperature") == attendu
    assert ("presence_penalty" in vus[0]) is (attendu == 0.7)
