"""La réflexion choisie par l'opérateur vaut aussi en routage automatique
(2026-10-01, bouton « Réflexion » du chat).

Avant, `forced_thinking` et le budget n'avaient d'effet qu'avec un modèle
choisi à la main : en « Auto » — le mode par défaut —, le réglage partait
au serveur et n'était appliqué par rien. Il l'est désormais au modèle
retenu, dans la mesure où son gabarit l'accepte, et la raison du routage
dit quand il ne l'accepte pas.
"""
from __future__ import annotations

import asyncio

from backend.core.router import ModelRouter, RoutingDecision


def _routeur() -> ModelRouter:
    return ModelRouter({
        "roles": {"standard": {"model": "interrupteur", "tier": "fast", "num_ctx": 65536}},
        "routing": {"conversation": ["standard"]},
        "thinking": {"default": False},
        "llamacpp": {
            "interrupteur": {"thinking_control": "switch"},
            "autonome": {"thinking_control": "model"},
            "muet": {"thinking_control": "none"},
        },
    })


def _decision(modele: str) -> RoutingDecision:
    return RoutingDecision(task_type="conversation", role="standard", model=modele,
                           tier="fast", reason="priorité par défaut")


def test_un_gabarit_a_interrupteur_prend_la_reflexion_et_la_limite():
    d = _routeur().avec_reflexion_choisie(_decision("interrupteur"), thinking=True,
                                          reasoning_budget_tokens=512)
    assert d.thinking is True and d.reasoning_budget_tokens == 512
    assert "réglée par l'opérateur" in d.reason


def test_un_modele_qui_decide_seul_prend_la_limite_pas_l_interrupteur():
    d = _routeur().avec_reflexion_choisie(_decision("autonome"), thinking=True,
                                          reasoning_budget_tokens=256)
    assert d.thinking is False and d.reasoning_budget_tokens == 256


def test_un_modele_sans_canal_de_raisonnement_le_dit_au_lieu_de_l_ignorer():
    d = _routeur().avec_reflexion_choisie(_decision("muet"), thinking=True)
    assert d.thinking is False and d.reasoning_budget_tokens is None
    assert "sans effet" in d.reason


def test_reflexion_coupee_pas_de_limite_a_poser():
    d = _routeur().avec_reflexion_choisie(_decision("interrupteur"), thinking=False,
                                          reasoning_budget_tokens=512)
    assert d.thinking is False and d.reasoning_budget_tokens is None


def test_sans_reglage_la_decision_ne_change_pas():
    d = _decision("interrupteur")
    assert _routeur().avec_reflexion_choisie(d) is d


def test_le_routage_automatique_de_l_agent_l_applique(fake_ollama_client, models_config):
    """Le chemin réel : `BaseAgent.routing_decision` sans rôle forcé."""
    from backend.agents.hermes_prime import HermesPrimeAgent

    agent = HermesPrimeAgent(fake_ollama_client, ModelRouter(models_config), models_config)
    sans = asyncio.run(agent.routing_decision("conversation"))
    avec = asyncio.run(agent.routing_decision("conversation", forced_thinking=not sans.thinking))
    controle = ((models_config.get("llamacpp") or {}).get(sans.model) or {}).get("thinking_control")
    if controle == "switch":
        assert avec.thinking is (not sans.thinking)
    assert avec.reason != sans.reason
