"""À quelle exécution appartient ce qui se passe en ce moment.

## Le manque

Les événements d'exécution existaient — `execution.*`, `filesystem.*`,
`mission.*`, `validation.request` — et presque aucun ne
disait **de quelle mission** il parlait. `execution.task_started` portait
un `task_id`, `validation.request` un chemin, un appel d'outil de Hermes
Agent rien du tout. Une vue d'exécution ne pouvait donc rien en faire :
pour rattacher un événement à une mission, il aurait fallu deviner.

## La règle

**On ne devine pas.** Un événement est rattaché à une exécution par l'une
de trois preuves, et aucune autre :

1. son propre contenu (`mission_id`, `goal_id`) ;
2. le contexte du fil qui le publie — posé par le code qui exécute le
   nœud, juste avant de l'exécuter (`lier`) ;
3. une correspondance **enregistrée** au moment où elle est devenue
   vraie : la mission d'un objectif, la session ACP d'une tâche.

Ce qui ne passe par aucune des trois n'est rattaché à rien. Un événement
non rattaché est un événement de moins dans la vue ; un événement mal
rattaché est un mensonge dans la vue d'une autre mission.

## Pourquoi un `ContextVar`

Parce que les publieurs sont nombreux et ne se connaissent pas — l'outil
de fichier, Aegis, la session ACP — et qu'ils publient tous **dans le fil
qui exécute la tâche**. Le même mécanisme porte déjà le run courant
(`backend/runs/correlation.py`, G-32), mesuré pour traverser `_run_coro` ;
celui-ci l'étend aux autres identifiants au lieu d'en ouvrir un second.
"""

from __future__ import annotations

import contextvars
import threading
from dataclasses import asdict, dataclass, replace
from typing import Any, Optional


@dataclass(frozen=True)
class ContexteExecution:
    """Les identifiants d'une exécution en cours, tels qu'ils sont connus.

    Une chaîne vide se lit « inconnu », jamais « aucun ».
    """

    mission_id: str = ""
    goal_id: str = ""
    run_id: str = ""
    task_id: str = ""
    node_id: str = ""
    #: La tentative de la **tâche**, à partir de 1 — posée par
    #: `MissionExecutor.execute_task` (`task.retries + 1`). `0` : non connue.
    attempt: int = 0
    #: La tentative de la **mission**, à partir de 1 — posée par
    #: `node_execution.make_node_executor` depuis `mission.metadata["attempts"]`
    #: (`retry_policy.preparer_reprise`). `0` : non connue.
    #:
    #: Distincte d'`attempt` : une reprise de mission remet chaque tâche à
    #: zéro retries, donc `attempt` revient à 1 pour la deuxième tentative —
    #: deux preuves de deux tentatives de mission différentes se
    #: rattachaient alors au même (mission, nœud, tâche, attempt=1), sans
    #: moyen de les distinguer dans le journal.
    mission_attempt: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {cle: valeur for cle, valeur in asdict(self).items() if valeur}


_courant: contextvars.ContextVar[Optional[ContexteExecution]] = (
    contextvars.ContextVar("hermes_os_contexte_execution", default=None))


def courant() -> Optional[ContexteExecution]:
    return _courant.get()


def lier(**champs: Any) -> contextvars.Token:
    """Compléter le contexte courant, sans effacer ce qui était déjà connu.

    Le nœud pose `mission_id`/`node_id`/`task_id`, l'exécuteur de tâche y
    ajoute `run_id` et `attempt` : deux couches qui ne se connaissent pas,
    et dont aucune ne doit défaire l'autre.
    """
    base = _courant.get() or ContexteExecution()
    utiles = {cle: valeur for cle, valeur in champs.items() if valeur}
    return _courant.set(replace(base, **utiles))


def delier(jeton: contextvars.Token) -> None:
    _courant.reset(jeton)


# ── Les correspondances enregistrées ───────────────────────────────

_verrou = threading.Lock()
#: mission → objectif, relue de l'archive des objectifs de l'ancien moteur
#: autonome : c'est ce qui fait qu'un objectif archivé et sa mission ne sont
#: qu'une seule exécution dans la vue. Plus aucun objectif ne naît.
_objectif_de_mission: dict[str, str] = {}
#: session ACP de Hermes Agent → contexte. Un hook `pre_tool_call` ne
#: connaît que la session de l'agent ; sans cette correspondance, une
#: demande d'approbation venue de lui ne serait rattachée à aucune mission.
_contexte_de_session: dict[str, ContexteExecution] = {}
_MAX_SESSIONS = 512


def associer_mission(mission_id: str, goal_id: str) -> None:
    if mission_id and goal_id:
        with _verrou:
            _objectif_de_mission[mission_id] = goal_id


def objectif_de(mission_id: str) -> str:
    """L'objectif archivé qui porte cette mission, ou `""`.

    Cherché en mémoire, puis dans l'archive : la correspondance doit survivre
    au redémarrage, sinon la mission d'un ancien objectif s'afficherait
    détachée de lui.
    """
    if not mission_id:
        return ""
    with _verrou:
        trouve = _objectif_de_mission.get(mission_id, "")
    if trouve:
        return trouve
    try:
        from backend.runs.archives_objectifs import archive

        trouve = archive().objectif_de_mission(mission_id)
    except Exception:  # noqa: BLE001 - une corrélation ne casse rien
        trouve = ""
    if trouve:
        associer_mission(mission_id, trouve)
    return trouve


def associer_session(session_acp: str, contexte: Optional[ContexteExecution]) -> None:
    if not session_acp or contexte is None:
        return
    with _verrou:
        _contexte_de_session[session_acp] = contexte
        while len(_contexte_de_session) > _MAX_SESSIONS:
            _contexte_de_session.pop(next(iter(_contexte_de_session)))


def contexte_de_session(session_acp: str) -> Optional[ContexteExecution]:
    if not session_acp:
        return None
    with _verrou:
        return _contexte_de_session.get(session_acp)


def oublier_tout() -> None:
    """Pour les tests : repartir sans correspondance."""
    with _verrou:
        _objectif_de_mission.clear()
        _contexte_de_session.clear()


__all__ = [
    "ContexteExecution", "associer_mission", "associer_session", "contexte_de_session",
    "courant", "delier", "lier", "objectif_de", "oublier_tout",
]
