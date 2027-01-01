"""Oh My Pi désactivé ne se déguise plus en outil disponible qui échoue.

Incident nommé (tour des vues, 2026-09-28) : sous le coupe-circuit
HERMES_OHMYPI_ENABLED (2026-09-19), la vue Code affichait « Installé : no ·
Disponible : oui · 5 exécutions · succès 0 % ». Les « exécutions » étaient
les sondes de santé court-circuitées, et « disponible » ne lisait que l'état
de l'objet agent.
"""
from __future__ import annotations

from backend.tools.connectors.oh_my_pi import ohmypi_client
from backend.tools.connectors.oh_my_pi.ohmypi_client import OhMyPiClient


def test_health_probes_are_not_executions(monkeypatch):
    monkeypatch.setattr(ohmypi_client, "_ENABLED", False)
    c = OhMyPiClient()
    for _ in range(3):
        c.health_check()
    stats = c.stats()
    assert stats["total_executions"] == 0
    assert stats["enabled"] is False


def test_disabled_says_disabled_not_missing(monkeypatch):
    monkeypatch.setattr(ohmypi_client, "_ENABLED", False)
    r = OhMyPiClient().health_check()
    assert "désactivé" in r.error
