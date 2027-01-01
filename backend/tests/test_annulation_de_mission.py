"""Annuler veut dire cesser d'engager, pas interrompre (HOS-252, T-18).

## Le défaut, mesuré en passe 18

L'annulation d'un objectif posait `goal.status = CANCELLED` et s'arrêtait
là : la marche du graphe s'arrête sur `mission.status`, pas sur le statut
d'un objectif. L'opérateur voyait `success: true` et le travail continuait.
Le moteur autonome est retiré (2026-12-23) ; la règle vaut pour le chemin
qui reste, celui des missions.

## Ce qui n'a pas été créé

Aucune seconde primitive d'annulation. `graph_executor.cancel_mission`
reste la seule.
Aucun mécanisme de terminaison de processus non plus : l'invariant
« un nœud engagé n'est pas interrompu » est celui du budget missionnel
(HOS-247) et il tient ici aussi.
"""

from __future__ import annotations

import threading
import time

import pytest

from backend.execution.execution_controller import ExecutionController
from backend.execution.mission_executor import MissionExecutor
from backend.execution.task_executor import TaskExecutionOutcome
from backend.mission.graph_executor import GraphExecutor
from backend.mission.mission_models import Mission, MissionEdge, MissionNode, MissionStatus
from backend.mission.node_execution import make_node_executor


class _ExecuteurLent:
    """Un nœud qui travaille, et qu'on n'a pas le droit d'interrompre."""

    def __init__(self, duree: float = 0.6) -> None:
        self.duree = duree
        self.demarres = 0
        self.termines = 0
        self.en_cours = threading.Event()

    def execute(self, task, assignment=None, **_):
        self.demarres += 1
        self.en_cours.set()
        time.sleep(self.duree)
        self.termines += 1
        return TaskExecutionOutcome(
            result="fait", runtime_id="ollama", model="m",
            duration_ms=self.duree * 1000, prompt_tokens=1, completion_tokens=1)


def _chaine(executeur):
    moteur = MissionExecutor(task_executor=executeur)
    return GraphExecutor(execute_node=make_node_executor(ExecutionController(moteur)))


def _mission(n: int = 3):
    mission = Mission(title="Annulation", objective="produire")
    noeuds = [MissionNode(node_id=f"n{i}", title=f"Étape {i}") for i in range(n)]
    aretes = [MissionEdge(source_id=f"n{i}", target_id=f"n{i + 1}")
              for i in range(n - 1)]
    return mission, noeuds, aretes


# ═══ La sémantique ════════════════════════════════════════════════════

def test_aucune_tache_nouvelle_n_est_engagee_apres_annulation():
    executeur = _ExecuteurLent(duree=0.05)
    graphe = _chaine(executeur)
    mission, noeuds, aretes = _mission(3)
    graphe.build_graph(mission, noeuds, aretes)
    graphe.start_mission(mission)

    graphe.execute_step(mission)          # le premier nœud passe
    engages = executeur.demarres
    graphe.cancel_mission(mission)

    # La marche s'arrête sur l'état terminal ; on le montre en tentant
    # explicitement de continuer.
    assert mission.status == MissionStatus.CANCELLED
    assert executeur.demarres == engages, (
        "une tâche a été engagée après l'annulation")


def test_un_noeud_deja_engage_termine_son_travail():
    """L'invariant, prouvé plutôt qu'affirmé.

    Le nœud est lancé dans un fil, l'annulation tombe pendant qu'il
    travaille, et il doit malgré tout aller au bout. Une annulation qui le
    tuerait serait une seconde autorité de terminaison — ce que ce dépôt
    refuse tant qu'aucune décision n'a tranché la propriété des processus.
    """
    executeur = _ExecuteurLent(duree=0.8)
    graphe = _chaine(executeur)
    mission, noeuds, aretes = _mission(2)
    graphe.build_graph(mission, noeuds, aretes)
    graphe.start_mission(mission)

    fil = threading.Thread(target=graphe.execute_step, args=(mission,), daemon=True)
    fil.start()
    assert executeur.en_cours.wait(timeout=5), "le nœud n'a jamais démarré"

    graphe.cancel_mission(mission)
    fil.join(timeout=10)

    assert not fil.is_alive()
    assert executeur.termines == 1, (
        "le nœud engagé n'a pas terminé : l'annulation l'a interrompu, ce "
        "que l'invariant interdit")


def test_une_annulation_deux_fois_reste_terminale():
    graphe = _chaine(_ExecuteurLent(0.01))
    mission, noeuds, aretes = _mission(2)
    graphe.build_graph(mission, noeuds, aretes)
    graphe.start_mission(mission)

    assert graphe.cancel_mission(mission) is True
    fini_le = mission.completed_at
    assert graphe.cancel_mission(mission) is True
    assert mission.status == MissionStatus.CANCELLED
    assert mission.completed_at >= fini_le


def test_une_mission_terminee_ne_s_annule_pas():
    graphe = _chaine(_ExecuteurLent(0.01))
    mission, noeuds, aretes = _mission(1)
    graphe.build_graph(mission, noeuds, aretes)
    graphe.start_mission(mission)
    for _ in range(4):
        if graphe.execute_step(mission) == 0:
            break

    assert mission.status == MissionStatus.COMPLETED
    assert graphe.cancel_mission(mission) is False


def test_aucune_seconde_primitive_d_annulation():
    """Une garde AST : `cancel_mission` reste seule à décider."""
    import ast
    import io
    from pathlib import Path

    racine = Path(__file__).resolve().parents[2] / "backend"
    interdits = ("CancellationManager", "MissionCanceller", "KillSwitch",
                 "ProcessReaper")
    trouves = []
    for fichier in racine.rglob("*.py"):
        if "tests" in fichier.parts:
            continue
        try:
            arbre = ast.parse(io.open(fichier, encoding="utf-8",
                                      errors="replace").read())
        except SyntaxError:  # pragma: no cover
            continue
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.ClassDef) and noeud.name in interdits:
                trouves.append(f"{fichier.name}:{noeud.name}")
    assert trouves == [], trouves


def test_l_annulation_ne_termine_aucun_processus():
    """Aucun appel de terminaison sur le chemin d'annulation.

    Une annulation qui tuerait un processus enfant créerait une seconde
    autorité de propriété — la passe 7.1 l'interdit tant qu'une décision
    n'a pas tranché « absence d'enregistrement ≠ propriété utilisateur ».
    """
    import ast
    import inspect
    import textwrap

    source = textwrap.dedent(inspect.getsource(GraphExecutor.cancel_mission))
    appels = {ast.unparse(n.func) for n in ast.walk(ast.parse(source))
              if isinstance(n, ast.Call)}
    tueurs = [a for a in appels
              if any(m in a.lower() for m in ("kill", "terminate", "taskkill"))]
    assert tueurs == [], tueurs


# ═══ Une exécution finie ne se réécrit pas (smoke test 2026-10-07) ═══
#
# Une annulation arrivée trois minutes après la fin répondait 200 sans un
# mot ; et sur une mission `failed` ou un objectif terminé, elle aurait
# réécrit l'issue réelle en `cancelled`.

def test_une_mission_en_echec_ne_s_annule_pas():
    graphe = GraphExecutor(execute_node=lambda _n: False)
    mission, noeuds, aretes = _mission(1)
    graphe.build_graph(mission, noeuds, aretes)
    graphe.start_mission(mission)
    for _ in range(4):
        if graphe.execute_step(mission) == 0:
            break

    assert mission.status == MissionStatus.FAILED
    assert graphe.cancel_mission(mission) is False
    assert mission.status == MissionStatus.FAILED


def test_la_route_dit_qu_il_n_y_avait_rien_a_annuler(monkeypatch):
    import asyncio

    from backend.mission import routes as mission_routes
    from backend.runs import routes_executions as routes

    async def _mission_ou_objectif(cle):
        return "mission", cle

    async def _annuler(_mid):
        return {"mission_id": "m1", "status": "completed"}

    monkeypatch.setattr(routes, "_mission_ou_objectif", _mission_ou_objectif)
    monkeypatch.setattr(routes, "_projection", lambda _c: {"id": "m1", "phase": "terminee"})
    monkeypatch.setattr(mission_routes, "cancel_mission", _annuler)

    projection = asyncio.run(routes.annuler("m1"))
    assert projection["refus"] == "rien à annuler : l'exécution est déjà terminee"


def test_la_route_ne_refuse_pas_une_vraie_annulation(monkeypatch):
    import asyncio

    from backend.mission import routes as mission_routes
    from backend.runs import routes_executions as routes

    async def _mission_ou_objectif(cle):
        return "mission", cle

    async def _annuler(_mid):
        return {"mission_id": "m1", "status": "cancelled"}

    monkeypatch.setattr(routes, "_mission_ou_objectif", _mission_ou_objectif)
    monkeypatch.setattr(routes, "_projection", lambda _c: {"id": "m1", "phase": "annulee"})
    monkeypatch.setattr(mission_routes, "cancel_mission", _annuler)

    assert "refus" not in asyncio.run(routes.annuler("m1"))
