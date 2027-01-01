"""Real task execution (R-001).

This module replaces the one simulated step in an otherwise real pipeline.
``MissionExecutor.execute_task`` already coordinated an agent, a runtime, skills
and tools, then validated, retried and scheduled — all real. Between the
coordination and the validation sat:

    # 2. Simulate execution (in real system, this calls the agent via runtime)
    task.result = f"Simulated result for: {task.title}"
    task.duration_ms = 42.0  # simulated

So every mission "completed" with a fabricated result and a constant duration,
and the validator — which only checks that a result is present — passed it.
:class:`RealTaskExecutor` is the "calls the agent via runtime" the comment
promised.

Design constraints it has to respect:

* **Never fabricate.** If no runtime can serve the task, it raises
  :class:`RuntimeUnavailableError`. A task that could not run must fail, not
  report success with an invented result.
* **Sync entry point.** ``MissionExecutor`` is synchronous and is called from
  FastAPI's threadpool, while the Ollama client is async. The bridge is a
  dedicated background loop owned by this executor (see :meth:`_run_coro`)
  rather than ``asyncio.run``, which would fail when a loop is already running
  in the calling thread.
* **Real telemetry.** Latency is measured with ``perf_counter``; token counts
  and the model actually used come from the runtime's own response, not from an
  estimate.

Known, documented limitation (HOS-069 audit, narrowed by G-11): ``assigned_tools``
(AgentCoordinator's pick, an unrelated keyword-matched recommendation over
the MCP plugin catalogue — see agent_coordinator.py's ``_select_tools``)
is still only ever a text hint, never invoked as a real tool/MCP call —
wiring it up would mean either building a second tool-dispatch bridge for
a namespace neither real path can reach, or, on the hermes-agent path,
Hermes OS choosing the brain's tools for it, which HOS-085 already forbids.
What G-11 fixed: the report a mission produces no longer repeats that
guess as fact. ``TaskExecution.tools_used`` / ``ExecutionReport.tools_used``
(mission_executor.py) now carry what ``_run_tool_loop`` actually called,
not what the coordinator recommended — see ``tools_invoked`` in this
executor's own outcome metadata, below. What *is* now real: when a
task's Mission is bound to an ACTIVE, validated Project (Workspace/
Filesystem tool layer, ``workspace_project_for`` below), this executor
offers the model real ``workspace_*`` filesystem tools and actually
executes them — the same real Aegis-gated ``file_tools.py`` calls the
Assistant chat makes, via the shared
``backend/tools/workspace_chat_tools.py`` adapter. This is deliberately
NOT built on ``BaseAgent.respond_events()`` (the chat path's own
tool-calling loop): that method does its own model selection via
``ModelRouter``, which would silently discard this executor's own
model resolution, VRAM admission checking, and cloud/local fallback —
all real, tuned machinery this executor must keep. Instead the loop
below is built directly on the same underlying primitive
(the local-backend client's `chat_events(tools=...)`, Ollama or llama.cpp — see build_inference_client), bounded the same way
(``_MAX_TOOL_ROUNDS``, mirroring ``agents/base_agent.py``'s own
constant), reusing this executor's already-resolved model/num_ctx.
Nothing here bypasses Aegis's tool-call security gate: every
``workspace_*`` call still goes through ``file_tools.py``'s real
``_check()``/Aegis evaluation exactly like the chat path's calls do.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, Callable, Optional

from .admission_de_tache import AdmissionDeTache
from .appel_du_modele import AppelDuModele
from .tache_par_l_agent import TacheParHermesAgent
from .objectif_et_mesure import (
    _avec_wattmetre,
    _estimate_tokens,
)
from .reglages_executeur import (
    ATTENTE_OCCUPATION_S,
    _HERMES_AGENT_FALLBACK_MODEL,
    _HERMES_AGENT_TOOLSETS,
    _harnais_par_defaut,
    _parametres_du_rappel,
    _runtime_demande,
    budget_du_tour,
)
from .resultat_de_tache import (
    RuntimeUnavailableError,
    TaskExecutionOutcome,
    TourAnnuleError,
    _cause_de,
)

logger = logging.getLogger("hermes_os.execution.task")


#: Importe au niveau module : `_apres_des_tours_perdus` est une fonction
#: de module, pas une methode, et le registre n'importe pas l'executeur.
from backend.runs.consommation import ObservationPhysique


class RealTaskExecutor(AdmissionDeTache, TacheParHermesAgent, AppelDuModele):
    """Executes a task by driving a real runtime and recording real telemetry.

    Args:
        chat: ``async (messages, model) -> object`` performing real inference.
            Defaults to the process-wide Ollama client.
        model_for: maps a task/agent to the model to use.
        workspace_manager: when supplied, each result is written as a real
            artifact so the output leaves a trace on disk.
        on_event: the shared event dispatcher.
        on_execution: ``(task, model, duration_ms, tokens_used, success) ->
            None``, called after every attempt — success or failure — with
            measured telemetry. The bootstrap wires this to Model
            Intelligence's profiler (HOS-065), which otherwise never learned
            from a single real execution (see CHANGELOG).
        on_runtime_result: ``(runtime_id, duration_ms, success) -> None``,
            called alongside ``on_execution`` with the runtime that actually
            served (or was attempted for) this call. The bootstrap wires
            this to the RAL runtime registry's health monitor (HOS-072),
            which otherwise never learned from a real execution either —
            ``GET /api/v1/runtimes`` reported permanently-empty metrics.
        num_ctx_for: maps a task to the context window to request — the
            per-role value real benchmarks informed (HOS-065C), not the one
            global default every call used to fall back to regardless of
            which model answered it. None (the default) preserves the old
            behaviour: the client's own configured default applies.
        cloud_chat: same shape as ``chat``, talking to OpenRouter instead of
            Ollama (HOS-066C). None (the default) disables cloud entirely —
            every task runs local, unchanged from before this existed.
        runtime_for: maps a task to ``"openrouter"``/``"ollama"``/None — the
            runtime AdaptiveRouter actually chose for it. Only ``"openrouter"``
            with ``cloud_chat`` set attempts a cloud call; anything else runs
            local exactly as before.
        local_fallback_for: maps a task to a real *local* model to retry
            against if the cloud call fails for any reason (quota exhausted,
            network error, model unavailable). Retrying against a real,
            different runtime is not fabrication — it is the automatic
            cloud-to-local fallback the escalation feature exists for.
        timeout_s: hard ceiling on one inference call.
        resource_manager: real GPU/VRAM telemetry (HOS-069,
            backend/runtime/resources/resource_manager.py — already existed,
            was never consulted by anything in the execution path). None
            (the default) disables admission checking entirely, matching
            prior behaviour: a task never waited for VRAM before this.
        vram_gb_for: maps a resolved model tag to its measured VRAM
            footprint (config/models.yaml's ``vram_gb``, from HOS-065C's
            real benchmarks — not a guess). Required alongside
            ``resource_manager`` for admission checking to actually run;
            either alone is a no-op.
        vram_wait_s / vram_poll_interval_s: how long to wait for VRAM to
            free up (another task finishing) before failing the task as
            ``RuntimeUnavailableError`` rather than risking the exact
            VRAM-exhaustion GraphExecutor's bounded parallelism (HOS-068)
            was already built to avoid.
        list_running_for / unload_for: real resident-model listing and
            active unload (HOS-072) — past the halfway point of the VRAM
            wait above, actively frees another resident model's VRAM
            instead of only ever waiting for its own keep_alive timer
            (up to 10 minutes by default). None (the default) builds real
            Ollama calls on demand; tests inject fakes to stay hermetic.
        workspace_project_for: ``(task) -> (project_id, project_root) |
            None`` — resolves the task's owning Mission's bound, ACTIVE,
            validated Project (Workspace/Filesystem tool layer). None
            (the default, and whatever this returns for a given task)
            means: behave exactly as before this existed — one plain
            chat completion, no tools. Only when this resolves to a real
            (project_id, project_root) pair does execute() route through
            the real, Aegis-gated workspace tool-calling loop instead.
    """

    def __init__(
        self,
        chat: Optional[Callable[..., Any]] = None,
        *,
        model_for: Optional[Callable[[Any], str]] = None,
        workspace_manager: Any = None,
        on_event: Optional[Callable] = None,
        on_execution: Optional[Callable[[Any, str, float, int, bool], None]] = None,
        on_runtime_result: Optional[Callable[[str, float, bool], None]] = None,
        num_ctx_for: Optional[Callable[[Any], Optional[int]]] = None,
        cloud_chat: Optional[Callable[..., Any]] = None,
        runtime_for: Optional[Callable[[Any], Optional[str]]] = None,
        local_fallback_for: Optional[Callable[[Any], Optional[str]]] = None,
        repli_local_for: Optional[Callable[[Any], bool]] = None,
        timeout_s: float = 180.0,
        default_model: str = "qwen3.5:4b",
        resource_manager: Any = None,
        vram_gb_for: Optional[Callable[[str], Optional[float]]] = None,
        vram_wait_s: float = 20.0,
        attente_occupation_s: float = ATTENTE_OCCUPATION_S,
        vram_poll_interval_s: float = 1.0,
        list_running_for: Optional[Callable[[], Any]] = None,
        unload_for: Optional[Callable[[str], Any]] = None,
        workspace_project_for: Optional[Callable[[Any], Optional[tuple[str, str]]]] = None,
        hermes_toolsets: tuple[str, ...] = _HERMES_AGENT_TOOLSETS,
        mission_brief_for: Optional[Callable[[Any], Optional[str]]] = None,
        upstream_results_for: Optional[Callable[[Any], Optional[str]]] = None,
        livrables_pour: Optional[Callable[[Any], Optional[str]]] = None,
        perimetre_pour: Optional[Callable[[Any], dict]] = None,
        journal_pour: Optional[Callable[[Any], Optional[str]]] = None,
        connaissances_pour: Optional[Callable[[Any], Optional[str]]] = None,
        relais_pour: Optional[Callable[[Any], Any]] = None,
        agentic_capable_for: Optional[Callable[[str], Optional[bool]]] = None,
        agentic_fallback_model: str = _HERMES_AGENT_FALLBACK_MODEL,
        agentic_timeout_s: Optional[float] = None,
        harnais_actif: Optional[bool] = None,
        cloud_par_l_agent: bool = False,
    ) -> None:
        # §9.4 : une tâche routée au cloud est servie par Hermes Agent, sur
        # le fournisseur, après l'accord de l'opérateur — et non plus par
        # `cloud_chat`, une complétion nue sans agent. Posé par le
        # démarrage ; les tests qui injectent un `cloud_chat` gardent le leur.
        self._cloud_par_l_agent = bool(cloud_par_l_agent)
        self._agentic_timeout_s = (budget_du_tour()
                                   if agentic_timeout_s is None
                                   else agentic_timeout_s)
        # Le harnais — une session d'agent qui dure toute la mission —
        # est le mode normal. Le défaut vient de l'environnement pour
        # qu'un opérateur puisse revenir au mode jetable sans
        # redéployer, et surtout pour que la suite de tests puisse le
        # couper d'un seul endroit : autrement un test unitaire
        # lancerait un vrai agent dès que le backend tourne sur la
        # machine, et mesurerait donc l'état du poste, pas le code.
        self._harnais_actif = (_harnais_par_defaut() if harnais_actif is None
                               else bool(harnais_actif))
        self._hermes_toolsets = hermes_toolsets
        self._mission_brief_for = mission_brief_for
        self._upstream_results_for = upstream_results_for
        self._livrables_pour = livrables_pour
        self._perimetre_pour = perimetre_pour
        self._journal_pour = journal_pour
        self._connaissances_pour = connaissances_pour
        # HOS-229 : le contrat et les preuves, qui n'atteignaient
        # aucun prompt. Voir `backend/mission/relais.py`.
        self._relais_pour = relais_pour
        #: Jetons estimés du relais de chaque tâche en préparation, repris au
        #: tour d'agent pour être posés à côté du compte réel (runs/jetons_estimes).
        self._estimation_relais: dict[str, int] = {}
        self._agentic_capable_for = agentic_capable_for
        self._fallback_model = agentic_fallback_model
        self._chat = chat
        self._model_for = model_for
        self._workspace = workspace_manager
        self._on_event = on_event
        self._on_execution = on_execution
        self._on_runtime_result = on_runtime_result
        self._num_ctx_for = num_ctx_for
        self._cloud_chat = cloud_chat
        self._runtime_for = runtime_for
        self._local_fallback_for = local_fallback_for
        # Routage hybride : la politique dit si une tâche cloud qui échoue
        # peut reprendre en local (`ral/routage_hybride.py`).
        self._repli_local_for = repli_local_for
        self._timeout_s = timeout_s
        self._default_model = default_model
        self._resource_manager = resource_manager
        # 2026-09-26 (llama.cpp chantier §2/§3) : construit paresseusement
        # par `_lease_broker()`, sur ce même `ResourceManager` — jamais un
        # second gestionnaire de capacité.
        self._broker: Any = None
        # §9.1 : l'ordonnanceur de baux — voir `_ordonnanceur()`.
        self._ordo: Any = None
        self._vram_gb_for = vram_gb_for
        # Fabrique du wattmètre (`benchmark_suite.energie.Wattmetre`) ; None
        # = le vrai, inerte sans capteur. Injectable pour les tests.
        self._wattmetre_factory = None
        self._vram_wait_s = vram_wait_s
        self._attente_occupation_s = attente_occupation_s
        self._vram_poll_interval_s = vram_poll_interval_s
        self._list_running_for = list_running_for
        self._unload_for = unload_for
        self._workspace_project_for = workspace_project_for

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._loop_lock = threading.Lock()

        self._lock = threading.Lock()
        self._executions = 0
        self._failures = 0
        self._total_ms = 0.0
        self._total_tokens = 0

    # ── async/sync bridge ────────────────────────────────────────────

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        """A dedicated loop in a daemon thread, created on first use.

        Not ``asyncio.run``: this executor is called from FastAPI's threadpool
        and from background schedulers, and ``asyncio.run`` raises if the
        calling thread already has a running loop. Owning one loop also keeps
        the HTTP client's connection pool warm across tasks.
        """
        with self._loop_lock:
            if self._loop is not None and not self._loop.is_closed():
                return self._loop

            ready = threading.Event()

            def runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                ready.set()
                loop.run_forever()

            self._loop_thread = threading.Thread(
                target=runner, name="hermes-task-executor", daemon=True
            )
            self._loop_thread.start()
            ready.wait(timeout=10)
            if self._loop is None:  # pragma: no cover - thread start failure
                raise RuntimeUnavailableError("could not start the executor event loop")
            return self._loop

    def _run_coro(self, coro: Any, timeout: float) -> Any:
        loop = self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            # Cesser d'attendre n'arrête rien : sans `cancel`, la coroutine
            # continuait sur la boucle de l'exécuteur — un tour d'agent
            # vivant, sans bail, que la reprise suivante coupait en
            # arrêtant llama-server sous lui (run 6 du 2026-10-07).
            future.cancel()
            raise

    def close(self) -> None:
        """Stop the background loop. Called by the bootstrap on shutdown."""
        with self._loop_lock:
            loop, thread = self._loop, self._loop_thread
            self._loop, self._loop_thread = None, None
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=5)

    # Alias so the bootstrap's shutdown probe finds it.
    shutdown = close

    # ── the real work ────────────────────────────────────────────────

    def execute(self, task: Any, assignment: Any = None) -> TaskExecutionOutcome:
        """Run one task for real, or raise.

        Raises:
            RuntimeUnavailableError: no runtime could serve the task. The caller
                must fail the task — fabricating a result is what R-001 exists
                to remove.
        """
        runtime_brut = (getattr(assignment, "runtime_id", "")
                        or getattr(task, "assigned_runtime", ""))
        runtime_id = _runtime_demande(runtime_brut)
        num_ctx = self._resolve_num_ctx(task)
        workspace = self._resolve_workspace(task)

        chat = self._chat or self._default_chat
        runtime_demande = self._resolve_runtime(task)

        # HOS-243 : un seul point d'arbitrage. Deux décideurs avaient un
        # avis sur cette requête — le coordinateur (ou
        # `autonomous.DecisionEngine`) via `assigned_runtime`, et
        # `AdaptiveModelRouter` via `_resolve_runtime` — et lequel gagnait
        # était une propriété émergente de l'ordre de ces lignes. La
        # précédence est maintenant déclarée, une fois, et testable.
        #
        # `arbitrer` ne classe rien et n'interroge rien : il range des avis
        # déjà formés. Les six décideurs de ce dépôt restent où ils sont.
        from backend.ral.arbitrage import Proposition, arbitrer
        from backend.ral.arbitrage import _propre as _propre_ral
        from backend.runtime.execution_lease import porter

        modele_demande = self._resolve_model(task, assignment)
        decision = arbitrer(
            # La première proposition n'est **jamais** vide :
            # `_runtime_demande` transforme un non-choix en `hermes-agent`
            # depuis HOS-142, parce qu'une nuit entière s'est déroulée sans
            # Hermes Agent le jour où `"default"` est tombé dans la boucle
            # d'outils de Hermes OS. La source dit donc laquelle des deux
            # choses s'est produite ; la valeur, elle, ne bouge pas.
            [Proposition(
                "assignation explicite" if _propre_ral(runtime_brut)
                else "défaut HOS-142 — aucun runtime choisi",
                runtime=runtime_id),
             # Seul le décideur de la tâche peut faire monter vers le
             # cloud : c'est lui qui a la porte d'escalade (HOS-066C), et
             # lui seul (HOS-244).
             Proposition("décideur de la tâche", runtime=runtime_demande,
                         modele=modele_demande,
                         peut_monter=True)],
            defaut_runtime="hermes-agent",
            defaut_modele=self._default_model,
            cloud_joignable=self._cloud_joignable(modele_demande))
        if decision.impossible:
            # HOS-244 : un runtime **assigné** qui ne peut pas servir ne se
            # remplace pas en silence. `RuntimeUnavailableError` est le
            # contrat que ce module porte déjà pour ce cas — retryable, et
            # jamais la faute de la tâche — et `MissionExecutor` le classe
            # en `FOURNISSEUR` avec le remède `changer_de_fournisseur`.
            logger.warning("tâche %s : %s", getattr(task, "task_id", "?"),
                           decision.impossible)
            raise RuntimeUnavailableError(decision.impossible)
        runtime_id, model = decision.runtime, decision.modele
        use_cloud = runtime_id == "openrouter"
        if decision.repli:
            # HOS-241 : bascule silencieuse. Sans client cloud — pas de clé
            # OpenRouter configurée, le cas par défaut — une tâche
            # explicitement assignée au cloud tournait en local sans qu'un
            # seul message ne le dise. L'opérateur avait choisi ; le choix
            # était défait sans trace, et le registre inscrivait quand même
            # « openrouter » parce qu'il enregistrait l'intention.
            logger.warning("tâche %s : %s",
                           getattr(task, "task_id", "?"), decision.repli)
            if not self._repli_local_permis(task):
                raise RuntimeUnavailableError(
                    f"{decision.repli} ; le repli local est désactivé par la politique "
                    "de routage : la tâche s'arrête")

            # Le runtime retenu est local : le modèle doit l'être aussi.
            # Un modèle cloud refusé ne doit jamais partir dans la session locale.
            modele_local = self._resolve_local_fallback(task) or self._default_model
            if self._cloud_par_l_agent:
                from backend.ral import cloud_par_agent

                if cloud_par_agent.est_cloud(modele_local):
                    modele_local = self._default_model
            model = modele_local
            num_ctx = None

        requested_runtime = runtime_id
        hermes_agent_runs_it = (runtime_id == "hermes-agent"
                                and self._chat is None and not use_cloud)

        messages = self._build_messages(
            task, assignment, workspace, hermes_agent=hermes_agent_runs_it, cloud=use_cloud,
        )
        prompt_chars = sum(len(m.get("content", "")) for m in messages)

        # HOS-227 : la racine du workspace, donnée au pare-feu qui en a
        # besoin. Une expression régulière ne peut pas deviner où une
        # racine s'arrête — mesuré, elle réduisait
        # « …/alice/Projet360 Industry » à un jeton suivi du nom du
        # client, qui survivait donc au caviardage. Ici on la connaît.
        racines_du_prompt = [workspace[1]] if workspace else []

        # HOS-085: when Hermes Agent is the runtime it IS the brain — it owns
        # reasoning, tool selection and tool execution, reaching this very
        # backend's tools through its own MCP client (its config.yaml points
        # mcp_servers at http://127.0.0.1:{backend_port}/mcp (config.py,
        # 8000 by default — not the 8010 this comment cited until HOS-138
        # bis), the app mounted in
        # backend/main.py). Hermes OS must therefore NOT run its own
        # tool-calling loop on top: doing so made Hermes OS a second
        # cognitive orchestrator and silently bypassed Hermes entirely
        # whenever a mission was workspace-bound. _chat_with_tools_for stays
        # for the explicit local-Ollama runtime, which has no agent of its
        # own and would otherwise get no tools at all.
        boucle_d_outils = False
        if runtime_id == "hermes-agent" and self._chat is None and not use_cloud:
            chat = self._hermes_agent_chat_for(task, workspace)
        elif workspace is not None and not use_cloud:
            chat = self._chat_with_tools_for(workspace)
            boucle_d_outils = True

        started = time.perf_counter()
        lease = None
        energie: dict[str, Any] = {}
        # Ce que l'appel recevra : le modèle et le contexte routés, sauf sur
        # le chemin de l'agent où `_modele_pour_l_agent` peut les corriger.
        # Un `chat` injecté reçoit la demande du routeur, comme avant.
        modele_appele = model
        capacite: Optional[dict[str, Any]] = None
        # R-6 : la comptabilité physique de cette tentative. Passive — elle
        # lit `ResourceManager`, ne lui demande rien et ne décide de rien.
        observation = ObservationPhysique()
        observe = False
        # 2026-09-26 (llama.cpp chantier §2/§3) : calculé une seule fois,
        # ici, pour nourrir à la fois le `ModelLease` construit plus bas et
        # `extra` — une seconde lecture de `reasoning_config_for_model`
        # aurait pu diverger de la première et faire mentir le lease sur ce
        # que la requête envoie réellement.
        reasoning_effort: Optional[str] = None
        reasoning_budget: Optional[int] = None
        if not use_cloud and not hermes_agent_runs_it:
            from backend.core.config import reasoning_config_for_model

            reasoning_effort, reasoning_budget = reasoning_config_for_model(model)
        try:
            if use_cloud and self._cloud_par_l_agent:
                active_chat = self._cloud_par_l_agent_pour(task, workspace)
                # Un tour d'agent, pas une complétion : son budget.
                boucle_d_outils = True
            else:
                active_chat = self._cloud_chat if use_cloud else chat
            if not use_cloud:
                # §6.2 / R-1 : **plus d'exception pour le chemin agentique.**
                #
                # `runtime_id != "hermes-agent"` excluait précisément le
                # consommateur le plus lourd : un processus complet qui
                # charge un modèle et enchaîne jusqu'à douze tours sur la
                # même carte. Le chemin normal d'une mission liée à un
                # workspace passe par là — c'est-à-dire le cas courant.
                #
                # Ici et pas dans les adaptateurs : `_hermes_agent_chat_for`
                # rend une fermeture qui couvre **les deux** harnais, le
                # jetable (`hermes_agent_cli`) et le persistant (ACP). Une
                # porte par adaptateur en aurait fait deux, et le troisième
                # serait né sans.
                modele_admis = model
                if runtime_id == "hermes-agent":
                    # Smoke test 2026-10-07 : le modèle admis doit pouvoir
                    # servir la fenêtre de l'agent, et le bail se réserve au
                    # contexte qui sera **réellement** servi — pas au
                    # `num_ctx` du rôle routé, plus petit.
                    modele_admis, contexte_de_l_agent, capacite = self._modele_pour_l_agent(
                        model, str(getattr(task, "task_type", "") or ""), num_ctx,
                        _estimate_tokens("".join(str(m.get("content", "")) for m in messages)))
                    if hermes_agent_runs_it:
                        modele_appele, num_ctx = modele_admis, contexte_de_l_agent
                # R-6 : la ligne de base **avant** l'admission, donc avant
                # que ce run ne pousse quoi que ce soit sur la carte. La
                # prendre après ferait démarrer la mesure au-dessus de sa
                # propre empreinte.
                #
                # Chemin local seulement : un run cloud n'occupe pas cette
                # carte, et lui coller un relevé GPU de 1,6 s donnerait un
                # chiffre sans rapport avec lui.
                observe = True
                observation.relever(self._resource_manager, ligne_de_base=True)
                # 2026-09-26 (llama.cpp chantier §2/§3) : le `ModelLease`
                # correspondant au modèle/runtime réellement sélectionné,
                # pas une seconde estimation parallèle de ses paramètres —
                # `_admettre_et_reserver` ne consulte plus que ce contrat.
                # `runtime_id=None` (voir `_construire_le_lease`) laisse
                # `ModelRuntimeBroker` résoudre le moteur réel via
                # `resolved_backend_for`, la même autorité que ce module
                # appelait déjà directement sous `_backend_id_for`.
                lease = self._construire_le_lease(
                    modele_admis, str(getattr(task, "task_type", "") or ""),
                    num_ctx,
                    reasoning_effort=reasoning_effort,
                    reasoning_budget_tokens=reasoning_budget,
                )
                lease = self._admettre_et_reserver(lease, observation)
            # Les racines ne partent qu'au chemin cloud : c'est le seul
            # où quelque chose sort de la machine, et les ajouter au
            # chemin local casserait les appelants qui injectent leur
            # propre `chat` sans ce paramètre.
            #
            # reasoning_effort/reasoning_budget_tokens (2026-09-26, chantier
            # llama.cpp §6) suivent la même prudence : omis quand
            # `reasoning_config_for_model` ne trouve aucun réglage pour
            # `model` (le cas de tout modèle sans rôle qwen3.8-27b-iq3s-64k,
            # c'est-à-dire tous les faux `chat` injectés par les tests
            # existants) plutôt qu'envoyés en `None` — un appelant sans ce
            # paramètre n'est jamais atteint. Absent aussi pour Hermes
            # Agent : il possède son propre raisonnement, ce n'est pas à
            # Hermes OS de le lui dicter par ce biais.
            if use_cloud:
                extra: dict[str, Any] = {"racines": racines_du_prompt}
            else:
                extra = {}
                if not hermes_agent_runs_it:
                    if reasoning_effort is not None:
                        extra["reasoning_effort"] = reasoning_effort
                    if reasoning_budget is not None:
                        extra["reasoning_budget_tokens"] = reasoning_budget
            # §9.1 : le bail accompagne la coroutine sur la boucle de
            # l'exécuteur — sans lui, le client de moteur ne saurait pas
            # que cet appel est déjà couvert et en prendrait un second.
            attente = self._attente_d_appel(runtime_id, boucle_d_outils)
            if use_cloud and self._cloud_par_l_agent:
                # L'accord de l'opérateur se joue dans l'appel, avant le tour.
                from backend.security.annonce_accord import ATTENTE_OUTIL_S

                attente += ATTENTE_OUTIL_S
            appel = porter(lease, active_chat(messages=messages, model=modele_appele,
                                              num_ctx=num_ctx, **extra))
            if not use_cloud and (self._chat is None or self._wattmetre_factory is not None):
                # L'énergie de la carte pendant l'appel, quand un capteur
                # existe. Un appel cloud ne consomme pas cette carte ; un
                # `chat` injecté (tests, sondes) n'est pas une inférence
                # réelle — sauf si on lui fournit explicitement un wattmètre.
                appel = _avec_wattmetre(appel, energie, self._wattmetre_factory)
            response = self._run_coro(
                appel,
                # Une boucle a besoin de son propre budget — voir
                # _HERMES_AGENT_TIMEOUT_S. HOS-121 : la leçon avait été
                # apprise pour `hermes-agent` et jamais appliquée au chemin
                # frère. `_chat_with_tools_for` enchaîne jusqu'à
                # `mission_max_tool_rounds` inférences (12), et les 180 s de
                # `_timeout_s` couvraient la boucle **entière** — 15 s par
                # tour sur un matériel mesuré entre 13 et 89 tok/s.
                #
                # Mesuré sur l'essai Projets360 : la mission a tourné 878 s
                # et terminé 1/7 tâches, un nœud tombant sur
                # « runtime 'default' timed out after 180s » et bloquant les
                # cinq suivants. Signature identique à celle décrite six
                # lignes au-dessus de `_HERMES_AGENT_TIMEOUT_S`.
                attente,
            )
        except Exception as exc:
            if use_cloud and not self._repli_local_permis(task):
                # Routage hybride (2026-10-16) : l'opérateur a désactivé le
                # repli. La tâche s'arrête ici et dit pourquoi, au lieu de
                # tourner sur un modèle local qu'il avait écarté.
                self._record_failure()
                self._report_execution(task, model, (time.perf_counter() - started) * 1000.0, 0, False,
                                       runtime_id=runtime_id, cause=_cause_de(exc))
                raise RuntimeUnavailableError(
                    f"le cloud n'a pas servi la tâche ({type(exc).__name__}: {exc}) et le "
                    "repli local est désactivé par la politique de routage") from exc
            if use_cloud:
                # A real, different runtime exists (local) — retrying against
                # it is not fabrication, it is the automatic cloud-to-local
                # fallback this feature exists for. Any cloud failure
                # triggers it, not just quota exhaustion: a network hiccup or
                # a model going away deserves the same honest recovery.
                logger.warning(
                    "cloud runtime failed for task %s (%s: %s) — falling back to local",
                    getattr(task, "task_id", "?"), type(exc).__name__, exc,
                )
                fallback_model = self._resolve_local_fallback(task) or self._default_model
                # §9.4 : le repli d'une tâche cloud servie par l'agent reste
                # chez l'agent. Il partait en complétion nue (`chat`), soit
                # précisément le contournement que
                # `test_hermes_agent_is_the_brain` interdit sur une mission.
                chat_de_repli = chat
                if self._cloud_par_l_agent and self._chat is None:
                    chat_de_repli = self._hermes_agent_chat_for(task, workspace)
                    fallback_model, num_ctx, _ = self._modele_pour_l_agent(
                        fallback_model, str(getattr(task, "task_type", "") or ""), num_ctx,
                        _estimate_tokens("".join(str(m.get("content", "")) for m in messages)))
                # 2026-09-26 (llama.cpp chantier §2/§3) : ce repli charge un
                # modèle local réel — auparavant seule `_check_vram_admission`
                # (l'attente) couvrait ce chemin, jamais la réservation, ce
                # qui laissait le repli cloud→local contourner
                # `ResourceManager`/`ModelLease` exactement comme le chemin
                # agentique le faisait avant §6.2. Même lease, même
                # `_admettre_et_reserver`/`_liberer` que le chemin local
                # normal.
                fallback_lease = None
                try:
                    fallback_lease = self._construire_le_lease(
                        fallback_model, str(getattr(task, "task_type", "") or ""),
                        num_ctx)
                    fallback_lease = self._admettre_et_reserver(
                        fallback_lease, source="mission (repli cloud→local)")
                    response = self._run_coro(
                        porter(fallback_lease,
                               chat_de_repli(messages=messages, model=fallback_model,
                                             num_ctx=num_ctx)),
                        (self._attente_d_appel("hermes-agent", True)
                         if chat_de_repli is not chat else self._timeout_s),
                    )
                    model = modele_appele = fallback_model
                    # 2026-09-26 (llama.cpp chantier §6, audit final) :
                    # `"ollama"` en dur mentait pour tout modèle de repli
                    # que `build_inference_client` sert réellement via
                    # llama.cpp — le même défaut que `_backend_id_for`
                    # existe pour ne jamais reproduire ailleurs.
                    runtime_id = ("hermes-agent" if chat_de_repli is not chat
                                  else self._backend_id_for(fallback_model))
                except Exception as exc2:
                    self._record_failure()
                    self._report_execution(task, fallback_model,
                                           (time.perf_counter() - started) * 1000.0, 0, False,
                                           runtime_id=self._backend_id_for(fallback_model),
                                           cause=_cause_de(exc2))
                    raise RuntimeUnavailableError(
                        f"cloud runtime failed ({type(exc).__name__}: {exc}) and "
                        f"the local fallback also failed: {type(exc2).__name__}: {exc2}"
                    ) from exc2
                finally:
                    self._liberer(fallback_lease)
            elif isinstance(exc, TourAnnuleError):
                raise
            elif isinstance(exc, RuntimeUnavailableError):
                self._record_failure()
                self._report_execution(task, model, (time.perf_counter() - started) * 1000.0, 0, False,
                                       runtime_id=runtime_id,
                                       cause=_cause_de(exc))
                raise
            elif isinstance(exc, asyncio.TimeoutError):
                self._record_failure()
                self._report_execution(task, model, (time.perf_counter() - started) * 1000.0, 0, False,
                                       runtime_id=runtime_id,
                                       cause=_cause_de(exc))
                # Le budget réellement appliqué, pas `_timeout_s` : le
                # message annonçait 180 s même quand la boucle en avait eu
                # 900, ce qui envoyait droit sur la mauvaise constante.
                budget = self._budget_d_appel(runtime_id, boucle_d_outils)
                attente = self._attente_d_appel(runtime_id, boucle_d_outils)
                raise RuntimeUnavailableError(
                    f"runtime {runtime_id!r} timed out after {budget:.0f}s"
                    + (f" (attente prolongée jusqu'à {attente:.0f}s)"
                       if attente > budget else "")
                ) from exc
            else:
                self._record_failure()
                self._report_execution(task, model, (time.perf_counter() - started) * 1000.0, 0, False,
                                       runtime_id=runtime_id,
                                       cause=_cause_de(exc))
                # Anything the runtime layer raises means the work did not happen.
                raise RuntimeUnavailableError(
                    f"runtime {runtime_id!r} could not execute task "
                    f"{getattr(task, 'task_id', '?')}: {type(exc).__name__}: {exc}"
                ) from exc
        finally:
            # R-6 : le relevé final **avant** la libération. Après, notre
            # allocation a disparu et le compte des autres ne dirait plus
            # si ce run avait la carte pour lui seul.
            #
            # Ici plutôt qu'au retour normal : succès, exception, délai
            # dépassé, annulation et repli cloud passent tous par ce
            # `finally`, et un run en échec est justement celui dont on
            # veut savoir ce que la carte portait.
            if observe:
                observation.relever(
                    self._resource_manager,
                    lease.allocation_id if lease is not None else None)
                mesures = observation.to_dict()
                if mesures:
                    try:
                        task.ressources_physiques = mesures
                    except Exception:  # pragma: no cover - tâche factice
                        logger.debug("tâche sans champ de comptabilité",
                                     exc_info=True)
            # §6.2 : toutes les sorties passent ici — succès, exception,
            # délai dépassé, annulation, repli cloud. Une réservation qui
            # survit à sa tâche condamne la capacité pour les suivantes,
            # et rien ne viendrait la reprendre : le gestionnaire n'a pas
            # d'expiration.
            self._liberer(lease)

        duration_ms = (time.perf_counter() - started) * 1000.0
        content, meta = self._read_response(response)

        if not content.strip():
            self._record_failure()
            # Une complétion vide : c'est le modèle, et la taxonomie le
            # dit sur le message que l'on va lever juste après.
            self._report_execution(task, model, duration_ms, 0, False,
                                   runtime_id=runtime_id, cause="modele")
            raise RuntimeUnavailableError(
                f"runtime {runtime_id!r} returned an empty completion"
            )

        # The runtime recorded is the one that actually served the request, taken
        # from the response, not the one the coordinator asked for. Reporting the
        # requested runtime would reintroduce exactly the dishonesty R-001 exists
        # to remove — the old report claimed "ktransformers" for work nothing did.
        served_by = str(meta.get("provider") or "").strip() or runtime_id
        # HOS-242 : qui a servi les poids, distinct de la surface appelee.
        # `openrouter` est un routeur, pas un hebergeur : trois fournisseurs
        # amont peuvent servir le meme modele avec trois latences. Vide
        # quand la reponse ne le dit pas — jamais deduit du runtime, ce qui
        # ferait passer une supposition pour une mesure.
        fournisseur = str(meta.get("fournisseur") or "").strip()
        outcome = TaskExecutionOutcome(
            result=content,
            runtime_id=served_by,
            model=str(meta.get("model") or modele_appele),
            duration_ms=duration_ms,
            prompt_chars=prompt_chars,
            completion_chars=len(content),
            prompt_tokens=int(meta.get("prompt_tokens") or _estimate_tokens(
                "".join(m.get("content", "") for m in messages))),
            completion_tokens=int(meta.get("completion_tokens")
                                  or _estimate_tokens(content)),
            metadata={
                "provider": served_by,
                "fournisseur": fournisseur,
                "runtime_requested": requested_runtime,
                # HOS-242 : ce que le decideur avait demande, avant que
                # l'absence de client cloud ne le defasse. L'ecart entre
                # les deux **est** la trace du repli.
                "runtime_demande_par_le_routeur": runtime_demande or "",
                # §6.1 : le modèle que le **routeur** avait choisi, quand il
                # n'est pas celui qui a servi.
                #
                # Le repli de *runtime* était tracé depuis HOS-242 ; celui
                # de **modèle** ne l'était pas. Or `_agentic_model`
                # substitue tout modèle non prouvé agentique par
                # `_HERMES_AGENT_FALLBACK_MODEL`, et mesuré sur ce dépôt —
                # magasin de sondes vide — cela vise **la totalité** des
                # décisions : le routeur classe cinq tâches sur cinq
                # modèles différents, et cinq fois sur cinq c'est le repli
                # qui tourne. Sans cette clé, le registre disait quel
                # modèle avait servi sans jamais dire qu'un autre avait été
                # choisi, et « pourquoi ce modèle ? » n'avait pas de
                # réponse relisible.
                "modele_demande_par_le_routeur": model or "",
                # Smoke test 2026-10-07 : l'exigence de contexte, la
                # capacité du modèle engagé, ce qui a été servi, et les
                # candidats écartés avec leur raison. Absent hors du
                # chemin de l'agent : rien n'y a été examiné.
                **({"capacite_contexte": capacite} if capacite else {}),
                # HOS-243 : qui a tranché, et sur quels avis.
                "arbitrage": decision.to_dict(),
                "token_counts": "reported" if meta.get("prompt_tokens") else "estimated",
                # Real observability for the Workspace/Filesystem tool
                # layer: how many real workspace_* tool calls this task's
                # completion actually made (0 when no workspace was
                # bound, or the model never called one) — see
                # _run_tool_loop's ChatResponse.metadata.
                "tool_calls_made": int(meta.get("tool_calls_made") or 0),
                # G-11: which tools those calls actually named. Empty for
                # the hermes-agent path — Hermes OS does not observe what
                # Hermes Agent invokes over its own MCP connection (that
                # would mean this backend spying on the brain's own tool
                # loop), so this stays honestly empty rather than
                # borrowing AgentCoordinator's assigned_tools guess.
                "tools_invoked": list(meta.get("tools_invoked") or []),
                # Estimation de jetons confrontée au compte réel (premier
                # appel du tour), quand le harnais les a toutes deux.
                **({"jetons_estimes_vs_reels": meta["jetons_estimes_vs_reels"]}
                   if meta.get("jetons_estimes_vs_reels") else {}),
            },
        )
        outcome.artifact_path = self._persist_artifact(task, outcome)
        # Les jetons **générés et mesurés**, sinon 0 : le profileur en tire
        # `tokens_per_second`, que le routeur lit. Entrée + sortie, estimées,
        # donnaient au run 10 du 2026-10-07 (448 241 + 17 394) / durée — un
        # « débit » de centaines de jetons/s sur un 27B qui en décodait 15.
        jetons_mesures = outcome.completion_tokens if meta.get("completion_tokens") else 0
        if energie and jetons_mesures and (energie.get("duration_s") or 0) >= 1.0:
            # Marginal au-dessus du repos, prefill compris (aucun premier
            # jeton n'est observé ici) — la règle de `energie.bilan` : en
            # brut, la traîne et le repos pèsent plus que le décodage.
            net = energie["energy_j"] - (energie.get("power_idle_w") or 0.0) * energie["duration_s"]
            energie["energy_j_per_token"] = round(max(net, 0.0) / jetons_mesures, 4)
        outcome.metadata["energie"] = dict(energie) if energie else None
        self._report_execution(task, outcome.model, duration_ms, jetons_mesures,
                                True, runtime_id=outcome.runtime_id, energie=energie)

        with self._lock:
            self._executions += 1
            self._total_ms += duration_ms
            self._total_tokens += outcome.prompt_tokens + outcome.completion_tokens

        self._emit("execution.task_completed", {
            "task_id": getattr(task, "task_id", ""),
            "runtime": outcome.runtime_id,
            "model": outcome.model,
            "duration_ms": round(duration_ms, 1),
            "completion_tokens": outcome.completion_tokens,
        })
        logger.info(
            "task %s executed on %s/%s in %.0fms (%d completion tokens)",
            getattr(task, "task_id", "?"), outcome.runtime_id, outcome.model,
            duration_ms, outcome.completion_tokens,
        )
        return outcome

    def _persist_artifact(self, task: Any, outcome: TaskExecutionOutcome) -> str:
        """Write the completion as a real artifact, if a workspace is wired."""
        if self._workspace is None:
            return ""
        creator = getattr(self._workspace, "create_artifact", None)
        if not callable(creator):
            return ""
        try:
            artifact = creator(
                workspace_id=getattr(task, "node_id", "") or getattr(task, "task_id", ""),
                name=f"{getattr(task, 'task_id', 'task')}.md",
                content=outcome.result,
            )
            return str(getattr(artifact, "path", "") or getattr(artifact, "id", ""))
        except Exception:
            logger.debug("artifact persistence failed", exc_info=True)
            return ""

    def _record_failure(self) -> None:
        with self._lock:
            self._failures += 1

    def _report_execution(self, task: Any, model: str, duration_ms: float,
                          tokens_used: int, success: bool,
                          runtime_id: str = "", cause: str = "",
                          energie: Optional[dict[str, Any]] = None) -> None:
        """Remonter ce qui s'est passé, **et pourquoi** (HOS-231).

        `cause` est nommée par la taxonomie (HOS-225). Sans elle, un
        manque de VRAM, un quota épuisé et une mauvaise réponse arrivaient
        au profileur sous la même forme — `success=False` — et
        abaissaient identiquement le taux de réussite du modèle. Un
        modèle qui n'a pas pu tourner parce que la carte était pleine
        n'est pas un modèle qui a échoué.

        Passée en meilleur effort à un `on_execution` qui ne l'accepterait
        pas : ce rappel est injecté, et un appelant d'avant ce jalon ne
        doit pas devenir une erreur d'exécution.
        """
        if runtime_id and self._on_runtime_result is not None:
            try:
                self._on_runtime_result(runtime_id, duration_ms, success)
            except Exception:  # pragma: no cover - feedback must never break execution
                logger.debug("runtime health feedback failed", exc_info=True)
        if self._on_execution is None:
            return
        # Chantier Intelligence : ce que le journal des décisions rattache au
        # résultat — le runtime qui a servi, la comptabilité physique et
        # l'énergie mesurées. Passé par mot-clé à un rappel qui le déclare
        # seulement : la signature est lue, pas devinée par essai/erreur
        # (un `TypeError` levé *dans* le rappel rappelait l'ancienne forme).
        details = {"runtime_id": runtime_id,
                   "ressources": getattr(task, "ressources_physiques", None) or {},
                   "energie": dict(energie or {})}
        try:
            parametres = _parametres_du_rappel(self._on_execution)
            if "details" in parametres:
                self._on_execution(task, model, duration_ms, tokens_used,
                                   success, cause, details=details)
            elif len(parametres) >= 6 or "cause" in parametres:
                self._on_execution(task, model, duration_ms, tokens_used,
                                   success, cause)
            else:
                self._on_execution(task, model, duration_ms, tokens_used, success)
        except Exception:  # pragma: no cover - feedback must never break execution
            logger.debug("model execution feedback failed", exc_info=True)

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(topic, payload)
        except Exception:  # pragma: no cover - a notification must never fail work
            logger.debug("event emission failed", exc_info=True)

    # ── telemetry ────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            done = self._executions
            return {
                "executions": done,
                "failures": self._failures,
                "avg_duration_ms": round(self._total_ms / done, 1) if done else 0.0,
                "total_tokens": self._total_tokens,
                "simulated": False,
            }
