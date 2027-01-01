"""Non-régression du catalogue Claude Pro dans les routes de routage."""

from __future__ import annotations

import asyncio

from backend.ral import cloud_par_agent
from backend.runs import routes_executions
from backend.security import claude_subscription, cles_api


MODELE_ID = "claude-sonnet-5-5[1m]"


def _preparer_claude(monkeypatch, *, connecte: bool) -> None:
    """Isoler les routes de l'abonnement et empêcher tout accès OpenRouter."""
    monkeypatch.setattr(cles_api, "SERVICES", {})

    raison = "" if connecte else "Claude Pro déconnecté pour le test."
    monkeypatch.setattr(
        claude_subscription,
        "etat",
        lambda rafraichir=False: {
            "disponible": True,
            "connecte": connecte,
            "plan": "Claude Pro",
            "raison": raison,
        },
    )
    monkeypatch.setattr(
        claude_subscription,
        "modeles",
        lambda: [{
            "id": MODELE_ID,
            "nom": "Sonnet 5.5",
            "contexte": 1_000_000,
        }],
    )


def test_routage_expose_claude_pro_connecte_et_son_identifiant_complet(
    monkeypatch,
):
    _preparer_claude(monkeypatch, connecte=True)

    resultat = asyncio.run(routes_executions.routage_lire())
    cloud = resultat["cloud"]

    assert cloud["ouvert"] is True
    assert len(cloud["modeles"]) == 1
    assert cloud["modeles"][0]["id"] == (
        f"{claude_subscription.IDENTIFIANT}:{MODELE_ID}"
    )
    assert cloud["modeles"][0]["nom"] == "Sonnet 5.5"

    politique = asyncio.run(routes_executions.politique())
    assert politique["cloud_disponible"] is True


def test_routage_ne_propose_pas_claude_pro_deconnecte(monkeypatch):
    _preparer_claude(monkeypatch, connecte=False)

    resultat = asyncio.run(routes_executions.routage_lire())
    cloud = resultat["cloud"]

    assert cloud["ouvert"] is False
    assert cloud["modeles"] == []
    assert "Claude Pro déconnecté" in cloud["raison"]

    politique = asyncio.run(routes_executions.politique())
    assert politique["cloud_disponible"] is False
