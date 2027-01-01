"""node_execution.py's execute_node() -> TaskExecution.mission_id — the real
bug found while doing a live end-to-end verification of the Workspace/
Filesystem tool layer's Mission integration (HOS-084): RealTaskExecutor's
workspace_project_for(task) reads task.mission_id, but the TaskExecution
built here never carried it (the field did not even exist on the dataclass
before this fix), so a real Mission run through /api/v1/missions could
never resolve its bound Project no matter how correctly everything else
was wired — only the hand-built fakes in test_real_task_executor.py had
mission_id set, which is exactly why that suite stayed green while the
live path silently fell back to plain chat with no tool calls at all.
"""
from __future__ import annotations

from backend.execution.execution_controller import ExecutionController
from backend.execution.mission_executor import MissionExecutor
from backend.execution.task_executor import RealTaskExecutor


def _sans_inference():
    """Un MissionExecutor qui parcourt le vrai chemin sans rien inferer.

    Ces tests verifient la **propagation de `mission_id`** jusqu'a la
    TaskExecution, pas la production d'un resultat. Laisses sans stub, ils
    lancaient un vrai appel de modele — et depuis HOS-142, ou un runtime
    non choisi tombe sur Hermes Agent, un vrai **processus d'agent** : la
    suite se bloquait par intermittence, d'autant plus longtemps que la
    machine etait occupee ailleurs.

    Un test unitaire qui depend de la charge de la machine ne mesure plus
    le code. Meme lecon que pour `HERMES_HARNAIS` dans `conftest.py`.
    """
    return MissionExecutor(
        task_executor=RealTaskExecutor(
            chat=lambda **_: {"message": {"content": "fait"}, "model": "stub"}))
from backend.mission.mission_models import MissionNode
from backend.mission.node_execution import make_node_executor


def test_execute_node_propagates_node_mission_id_onto_task_execution():
    # A real controller exercises the real prepare/execute path end to
    # end, rather than re-deriving MissionExecutor's contract in a mock.
    controller = ExecutionController(_sans_inference())
    node = MissionNode(node_id="n1", title="Do a thing", mission_id="mission-real-123")

    execute_node = make_node_executor(controller)
    execute_node(node)

    execution = controller._executor  # noqa: SLF001 - reach the scheduler to inspect the registered task
    task = execution._scheduler.get_task("n1-task")  # noqa: SLF001
    assert task is not None
    assert task.mission_id == "mission-real-123"


def test_execute_node_leaves_mission_id_empty_when_node_has_none():
    controller = ExecutionController(_sans_inference())
    node = MissionNode(node_id="n2", title="Standalone node")  # mission_id defaults to ""

    execute_node = make_node_executor(controller)
    execute_node(node)

    task = controller._executor._scheduler.get_task("n2-task")  # noqa: SLF001
    assert task is not None
    assert task.mission_id == ""


def test_start_execution_route_propagates_mission_id_to_tasks(monkeypatch):
    """execution/routes.py's standalone /execution/start API — same fix,
    same reasoning: without this a real Mission id passed here could never
    let RealTaskExecutor resolve a bound Project either.

    ``_executor``/``_controller`` are process-wide singletons shared by
    every test that touches this route (the module's own comment: "in the
    real app, these would be injected") — asserting against them directly
    is order-dependent on whatever else ran in the same session (retention
    eviction, task_id collisions). Swap in fresh, test-local instances so
    this test observes only its own registration.
    """
    import backend.execution.routes as execution_routes

    fresh_executor = _sans_inference()
    monkeypatch.setattr(execution_routes, "_executor", fresh_executor)
    monkeypatch.setattr(execution_routes, "_controller", ExecutionController(fresh_executor))

    result = execution_routes.start_execution(
        goal="test goal",
        tasks=[{"id": "t1", "node_id": "t1", "title": "Task one"}],
        mission_id="mission-abc",
    )
    assert result["tasks_registered"] == 1

    task = fresh_executor._scheduler.get_task("t1")  # noqa: SLF001
    assert task is not None
    assert task.mission_id == "mission-abc"


def test_le_noeud_garde_le_modele_reellement_servi():
    """2026-09-30 : un objectif autonome terminé annonçait `models_used: []`.
    Le modèle servi existait sur la TaskExecution et s'arrêtait là —
    `preferred_runtime` ne porte, après exécution, que le fournisseur."""
    from backend.execution.task_executor import TaskExecutionOutcome

    class _Executeur:
        def execute(self, task, assignment=None, **_):
            return TaskExecutionOutcome(
                result="fait", runtime_id="llamacpp", model="ornith-1.5-9b-mtp-192k",
                duration_ms=1.0)

    controller = ExecutionController(MissionExecutor(task_executor=_Executeur()))
    node = MissionNode(node_id="n3", title="Produire", mission_id="m")
    assert make_node_executor(controller)(node) is True
    assert node.model_used == "ornith-1.5-9b-mtp-192k"


def test_l_atelier_ne_redemande_pas_un_modele_que_la_carte_ne_porte_pas(monkeypatch):
    """2026-12-24, fact_2bb7c0439f8c : Inkling refusé faute de place, redemandé quatre fois à 20 s l'attente, puis Bonsai
    pareil. L'orchestrateur change de modèle au premier refus ; une mission ordinaire, sans repli, garde ses reprises.
    Un serveur qui ne répond pas se reprend dans les deux cas : il peut revenir."""
    from types import SimpleNamespace

    import backend.mission.node_execution as ne
    from backend.execution.task_executor import RuntimeUnavailableError
    from backend.execution.resultat_de_tache import PlaceRefuseeError

    def appels(metadata, erreur):
        vus = []

        class _Refus:
            def execute(self, task, assignment=None, **_):
                vus.append(task.task_id)
                raise erreur

        monkeypatch.setattr(ne, "_mission", lambda _id: SimpleNamespace(metadata=metadata, project_id=""))
        node = MissionNode(node_id="n4", title="Revue", mission_id="m")
        assert make_node_executor(ExecutionController(MissionExecutor(task_executor=_Refus())))(node) is False
        assert node.result_summary.startswith("not executed:")  # ce que l'orchestrateur lit pour se replier
        return len(vus)

    place = PlaceRefuseeError("no VRAM admission for 'x' (14.6GB requested) after 20s: VRAM would reach 96% > 95%")
    panne = RuntimeUnavailableError("connection refused")
    atelier = {"factory_travail": "fact_x"}
    assert appels(atelier, place) == 1
    assert appels({}, place) > 1
    assert appels(atelier, panne) > 1
