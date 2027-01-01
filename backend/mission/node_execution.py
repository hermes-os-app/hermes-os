"""Adapter binding one mission DAG node to the shared execution engine.

``GraphExecutor`` has always taken an ``execute_node`` callable and nothing ever
supplied one, so it fell back to ``lambda n: True``: every node of every mission
created through ``/api/v1/missions`` was declared successful without any work
being done, while ``/api/v1/autonomous`` reached the real engine. This module is
the missing plug — not a second engine.

It performs no execution of its own. It translates a :class:`MissionNode` into
the :class:`TaskExecution` the engine already consumes, drives the exact
``prepare()`` → ``execute_task()`` sequence :class:`AutonomousOrchestrator` uses,
and reports the real outcome back to the DAG. Both surfaces therefore run the
same scheduler, coordinator, validation engine and task executor (R-002 P1).

HOS-069: routes through :class:`ExecutionController`, not the raw
``MissionExecutor``, so a real node execution registers where
``/api/v1/execution`` and the Cockpit's Execution Center can actually see it —
before this, they observed a completely disconnected, never-populated
controller (see ``_make_execution_controller``'s docstring in
service_registry.py).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from backend.mission import manifeste
from backend.mission.mission_models import MissionNode

logger = logging.getLogger("hermes_os.mission.node_execution")



#: Taille gardée de la réponse complète d'une tâche (`MissionNode.resultat`).
MAX_RESULTAT = 65536


def _texte_du_resultat(resultat: Any) -> str:
    """Le texte de la réponse : `content`/`output` d'un dict, sinon `str()`."""
    if isinstance(resultat, dict):
        for cle in ("content", "output", "text", "response"):
            if isinstance(resultat.get(cle), str):
                return resultat[cle]
    return str(resultat)

def _mission(mission_id: str) -> Any:
    """La mission telle que `/api/v1/missions` la voit, ou `None`.

    Résolue une seule fois par exécution de nœud et partagée entre
    `_racine` et `_tentative_mission` : les deux avaient leur propre essai/
    rattrapage sur le même `get_mission_by_id`, pour la même donnée.
    """
    if not mission_id:
        return None
    try:
        from backend.mission.routes import get_mission_by_id

        return get_mission_by_id(mission_id)
    except Exception:  # noqa: BLE001 - une mesure ne fait jamais échouer un nœud
        return None


def _racine(mission: Any) -> Optional[str]:
    """Le workspace autorisé de la mission, comme le voit l'exécuteur."""
    try:
        from backend.projects.store import authorized_root

        projet = getattr(getattr(mission, "context", None), "project_id", "") if mission else ""
        return authorized_root(projet) if projet else None
    except Exception:  # noqa: BLE001 - une mesure ne fait jamais échouer un nœud
        return None


def _tentative_mission(mission: Any) -> int:
    """La tentative **mission** en cours, à partir de 1.

    `retry_policy.preparer_reprise` incrémente `mission.metadata["attempts"]`
    puis remet tous les nœuds à `PENDING` et relance la marche : chaque
    nœud repart avec une `TaskExecution` neuve, donc `task.retries` (et
    l'`attempt` que `MissionExecutor.execute_task` pose) revient à 1. Sans
    ce compteur-ci, les preuves de la première et de la deuxième tentative
    de mission portaient le même `(mission, nœud, tâche, attempt=1)` —
    rattachées à deux moments distincts mais indiscernables l'une de
    l'autre dans le journal.
    """
    try:
        return int((getattr(mission, "metadata", None) or {}).get("attempts", 1)) if mission else 1
    except Exception:  # noqa: BLE001 - une mesure ne fait jamais échouer un nœud
        return 1


def make_node_executor(controller: Any) -> Callable[[MissionNode], bool]:
    """Return an ``execute_node`` hook that runs a node via ``controller``.

    Args:
        controller: the shared ``ExecutionController`` (wrapping the shared
            ``MissionExecutor``). If ``None`` the hook reports failure rather
            than success — a node whose controller is missing has not been
            executed, and saying otherwise is the defect this replaces.
    """

    def execute_node(node: MissionNode) -> bool:
        if controller is None:
            logger.error(
                "node %s cannot run: no execution controller is wired", node.node_id)
            return False

        from backend.execution.execution_models import (
            ExecutionMeta,
            ExecutionPriority,
            TaskExecution,
            TaskExecutionStatus,
        )

        task = TaskExecution(
            task_id=f"{node.node_id}-task",
            node_id=node.node_id,
            # Workspace/Filesystem tool layer (HOS-084) — without this,
            # RealTaskExecutor.workspace_project_for(task) always sees an
            # empty mission_id and never resolves the Mission's bound
            # Project, no matter how the Mission itself was created.
            mission_id=getattr(node, "mission_id", "") or "",
            title=node.title or node.description or node.node_id,
            description=getattr(node, "description", "") or "",
            status=TaskExecutionStatus.PENDING,
            assigned_runtime=getattr(node, "preferred_runtime", "") or "",
            modele_prefere=getattr(node, "preferred_runtime", "") or "",
            assigned_skills=list(getattr(node, "required_skills", []) or []),
            # HOS-070: feeds AgentCoordinator's real-matcher path
            # (CapabilityMatcher) when wired — see agent_coordinator.py.
            task_type=getattr(node, "type", "") or "",
            preferred_agent=getattr(node, "preferred_agent", "") or "",
        )
        mission = _mission(task.mission_id)
        meta = ExecutionMeta(
            mission_id=getattr(node, "mission_id", "") or node.node_id,
            user_goal=task.title,
            priority=ExecutionPriority.NORMAL,
            repli_par_l_appelant=bool((getattr(mission, "metadata", None) or {}).get("factory_travail")),
        )

        # Tout ce qui sera publié depuis ce fil — par l'exécuteur, l'outil
        # de fichier, Aegis, la session de l'agent — porte désormais la
        # mission et la tâche qu'il sert (`backend/runs/contexte_execution`).
        from backend.runs.contexte_execution import delier, lier

        jeton = lier(mission_id=task.mission_id, node_id=node.node_id,
                     task_id=task.task_id,
                     mission_attempt=_tentative_mission(mission))
        racine = _racine(mission)
        declares = list(getattr(node, "expected_outputs", None) or [])
        avant = manifeste.empreintes(racine, declares)
        try:
            reussi = _executer(node, task, meta)
        finally:
            delier(jeton)
        if reussi and avant:
            # Ce que la tâche avait la charge de modifier, et qu'elle a
            # laissé tel quel en se disant terminée (`manifeste.intacts`).
            node.livrables_intacts = manifeste.intacts(avant, manifeste.empreintes(racine, declares))
            if node.livrables_intacts:
                logger.warning("node %s terminé sans toucher ses livrables : %s",
                               node.node_id, ", ".join(node.livrables_intacts))
        return reussi

    def _executer(node: MissionNode, task: Any, meta: Any) -> bool:
        from backend.execution.execution_models import TaskExecutionStatus

        try:
            controller.start(meta, [task])
            outcome = controller.execute_task(meta.execution_id, task.task_id)
            # MissionExecutor.execute_task() resets task.status to PENDING
            # and increments task.retries on ValidationOutcome.RETRY (up to
            # its own max_retries=3), but never calls itself again — the
            # counter moved and nothing else did. Looping here is what
            # actually retries: ExecutionStateMachine already anticipates
            # exactly this re-entry (VALIDATING -> RUNNING is a valid
            # transition, see execution_state.py's own "retry" comment), so
            # no state-machine change was needed, just driving it again.
            # Naturally bounded: execute_task() itself stops returning
            # PENDING once its own retry ceiling is hit.
            while task.status == TaskExecutionStatus.PENDING:
                outcome = controller.execute_task(meta.execution_id, task.task_id)
        except Exception:
            # A node that raised has not succeeded. Report it and let the DAG
            # mark it failed; never swallow this into a success.
            logger.warning("node %s raised during execution",
                           node.node_id, exc_info=True)
            return False

        # HOS-069: the node is now terminal (COMPLETED or FAILED) — finalize
        # so /execution/{id} carries a real report and FeedbackLoop /
        # OptimizationEngine finally see this execution at all. Best-effort:
        # telemetry must never fail a node that otherwise ran correctly.
        try:
            controller.finalize(meta.execution_id)
        except Exception:
            logger.warning("finalize failed for execution %s", meta.execution_id,
                           exc_info=True)

        # Write the measured outcome back onto the node's own fields, so the DAG
        # and /missions/{id}/graph report what actually happened.
        node.actual_duration_ms = task.duration_ms
        node.completed_at = task.completed_at
        if task.assigned_runtime:
            node.preferred_runtime = task.assigned_runtime
        if getattr(task, "model_used", ""):
            node.model_used = task.model_used

        if outcome.get("runtime_available") is False:
            reason = outcome.get("error", "runtime unavailable")
            node.result_summary = f"not executed: {reason}"
            logger.warning("node %s could not run: %s", node.node_id, reason)
            return False

        if task.errors:
            node.result_summary = f"failed: {task.errors[-1]}"
        elif task.result is not None:
            summary = _texte_du_resultat(task.result)
            node.result_summary = summary[:500]
            node.resultat = summary[:MAX_RESULTAT]

        return task.status == TaskExecutionStatus.COMPLETED

    return execute_node
