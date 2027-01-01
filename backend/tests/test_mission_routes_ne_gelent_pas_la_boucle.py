"""Créer ou lancer une mission ne gèle plus l'API (2026-09-30).

## Le défaut, mesuré en direct

Le Cockpit créait une mission : `POST /missions` décompose la description
avec le modèle orchestrateur, llama-server rechargé compris. Cet appel
synchrone tournait **sur la boucle d'événements** — le journal du backend
n'a servi aucune requête pendant 47 s (07:17:24 → 07:18:11), et le proxy
de Next, coupé à 30 s, rendait un 500 : la mission était créée côté
serveur, jamais côté écran.

`/start` avait la même faute, en pire : avec une place de mission,
`execute_step` exécute son nœud sur le thread appelant, et
`await asyncio.sleep(0)` ne rend la main qu'entre deux nœuds. Le backend
restait muet des minutes par nœud — `/pause` compris.

Le test mesure ce qu'un opérateur subit : une coroutine témoin doit
continuer de battre pendant que la route travaille.
"""

from __future__ import annotations

import asyncio
import time

import backend.mission.routes as routes
from backend.mission.mission_models import MissionStatus

LENTEUR_S = 0.6


async def _battements_pendant(coro) -> tuple[object, int]:
    """Nombre de battements de 50 ms observés pendant ``coro``."""
    battements = 0
    fini = asyncio.Event()

    async def temoin() -> None:
        nonlocal battements
        while not fini.is_set():
            battements += 1
            await asyncio.sleep(0.05)

    tache = asyncio.create_task(temoin())
    try:
        resultat = await coro
    finally:
        fini.set()
        await tache
    return resultat, battements


class _PlanificateurLent:
    def plan(self, request):
        time.sleep(LENTEUR_S)
        raise RuntimeError("aucun plan : seul le temps compte ici")


class _ExecuteurDeGrapheLent:
    """Un nœud qui dure, exécuté comme le fait `GraphExecutor` à une place."""

    def __init__(self) -> None:
        self.passes = 0

    def build_graph(self, mission, nodes, edges):
        mission.nodes = {n.node_id: n for n in nodes}
        return []

    def start_mission(self, mission):
        mission.status = MissionStatus.RUNNING
        return True

    def execute_step(self, mission):
        self.passes += 1
        if self.passes > 1:
            return 0
        time.sleep(LENTEUR_S)
        mission.status = MissionStatus.COMPLETED
        return 1

    def get_progress(self, mission):
        return {}


def test_la_decomposition_ne_gele_pas_la_boucle(monkeypatch):
    monkeypatch.setattr(routes, "_planner", _PlanificateurLent())
    monkeypatch.setattr(routes, "_executor", None)
    monkeypatch.setattr(routes, "_missions", {})

    reponse, battements = asyncio.run(_battements_pendant(
        routes.create_mission({"title": "t", "description": "d"})))

    assert reponse["planned"] is False
    # Bloquante, la route ne laisse battre le témoin qu'une fois.
    assert battements >= 5, battements


def test_l_execution_d_un_noeud_ne_gele_pas_la_boucle(monkeypatch):
    executeur = _ExecuteurDeGrapheLent()
    monkeypatch.setattr(routes, "_executor", executeur)
    monkeypatch.setattr(routes, "_missions", {})
    monkeypatch.setattr(routes, "_check_mission_security", lambda m: None)
    monkeypatch.setattr(routes, "_record_episode", lambda m: None)

    async def scenario():
        cree = await routes.create_mission({
            "title": "t", "nodes": [{"title": "n"}]})
        return await _battements_pendant(routes.start_mission(cree["mission_id"]))

    reponse, battements = asyncio.run(scenario())

    assert reponse["status"] == MissionStatus.COMPLETED.value
    assert battements >= 5, battements
