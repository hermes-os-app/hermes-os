"""Declarative catalogue of every Hermes OS subsystem (HOS-066B).

One spec per subsystem, holding everything the assembly needs to know:

* how to build it (``factory``),
* what it needs built first (``dependencies``),
* which routers it owns and how to bind them to it (``route_binder``),
* which topics it publishes and consumes (for the dependency report).

Keeping all four in one place is what lets the bootstrap, the dependency-graph
validation (STEP 8) and the health orchestrator (STEP 9) be *derived* rather
than maintained in parallel — three hand-kept lists would drift the way the
``EventHub`` allow-list did.

Nothing here contains behaviour. Every factory calls an existing constructor and
every binder calls an existing ``create_*_routes`` hook or wraps existing
handler functions. No subsystem is reimplemented.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Optional

from backend.core.integration.component_registry import ComponentCategory

logger = logging.getLogger("hermes_os.bootstrap.services")

# A factory receives the container and returns the single instance.
Factory = Callable[[Any], Any]
# A binder receives (container, instance) and returns the routers to mount.
RouteBinder = Callable[[Any, Any], list[Any]]


@dataclass(frozen=True)
class ServiceSpec:
    """How to build, wire and expose one subsystem."""

    key: str
    name: str
    category: ComponentCategory
    factory: Factory
    dependencies: tuple[str, ...] = ()
    route_binder: Optional[RouteBinder] = None
    produced_events: tuple[str, ...] = ()
    consumed_events: tuple[str, ...] = ()
    description: str = ""
    #: Set for subsystems whose instance is a pre-existing module-level object
    #: that the container adopts rather than constructs, so "one instance only"
    #: holds across both access paths.
    adopts_module_singleton: bool = False
    capabilities: tuple[str, ...] = ()

    def component_id(self) -> str:
        return self.key


# ======================================================================
# Factories — each one calls an existing constructor, nothing more.
# ======================================================================


def _dispatcher(c: Any, source: str) -> Any:
    """The shared event seam, relabelled for one subsystem."""
    return c.get("event_dispatcher").scoped(source)


# ── Core / events ──────────────────────────────────────────────────────

def _make_event_hub(c: Any) -> Any:
    from backend.core.event_hub import get_event_hub

    return get_event_hub()


def _make_system_event_bus(c: Any) -> Any:
    from backend.events.system_event_bus import SystemEventBus

    return SystemEventBus(max_history=5000)


def _make_dispatcher(c: Any) -> Any:
    from backend.core.bootstrap.event_wiring import EventDispatcher

    return EventDispatcher(
        system_bus=c.get("system_event_bus"),
        event_hub=c.get("event_hub"),
    )


# ── Runtime layer ─────────────────────────────────────────────────────

def _make_resource_manager(c: Any) -> Any:
    """The resource manager, with a GPU monitor that actually probes hardware.

    ``ResourceManager`` defaults to ``NoopGPUMonitor()`` — the CI stub that
    always answers ``available=False`` — and nothing ever passed it a real one,
    so a production Hermes reported no GPU on a machine whose GPU was serving
    every inference. The real monitor is injected here rather than by changing
    that default, which keeps bare ``ResourceManager()`` construction hermetic
    for the unit suite.
    """
    from backend.runtime.resources.gpu_monitor import GPUMonitor
    from backend.runtime.resources.resource_manager import ResourceManager

    gestionnaire = ResourceManager(
        gpu_monitor=GPUMonitor(),
        on_event=_dispatcher(c, "resource_manager"),
    )
    # §9.1 : l'ordonnanceur de baux porte ce gestionnaire-ci, le même que
    # l'exécuteur de missions reçoit — une seule vérité de capacité.
    from backend.runtime.execution_lease import configurer_ordonnanceur

    configurer_ordonnanceur(gestionnaire)
    return gestionnaire


def _bind_resource_routes(c: Any, svc: Any) -> list[Any]:
    from backend.runtime.resources.routes import create_resource_routes

    return [create_resource_routes(svc)]


def _make_runtime_orchestrator(c: Any) -> Any:
    from backend.runtime.orchestrator.runtime_orchestrator import RuntimeOrchestrator

    return RuntimeOrchestrator(on_event=_dispatcher(c, "runtime_orchestrator"))


def _make_recovery_engine(c: Any) -> Any:
    from backend.runtime.recovery.recovery_engine import RecoveryEngine

    return RecoveryEngine(on_event=_dispatcher(c, "runtime_recovery"))


def _bind_recovery_routes(c: Any, svc: Any) -> list[Any]:
    from backend.runtime.recovery.routes import create_recovery_routes

    return [create_recovery_routes(svc)]


def _make_learning_engine(c: Any) -> Any:
    from backend.runtime.intelligence.learning_engine import LearningEngine

    return LearningEngine(on_event=_dispatcher(c, "runtime_intelligence"))


def _bind_intelligence_routes(c: Any, svc: Any) -> list[Any]:
    from backend.runtime.intelligence.routes import create_intelligence_routes

    return [create_intelligence_routes(svc)]


def _make_runtime_event_bus(c: Any) -> Any:
    from backend.runtime.events.event_bus import RuntimeEventBus

    return RuntimeEventBus(max_history=1000)


def _bind_runtime_event_routes(c: Any, svc: Any) -> list[Any]:
    from backend.runtime.events.routes import create_runtime_event_routes

    return [create_runtime_event_routes(svc)]


# ── Execution layer ───────────────────────────────────────────────────
#
# These two used to be private to AutonomousOrchestrator, which built its own
# RealTaskExecutor and its own MissionExecutor on construction. That is what
# made Hermes carry two disjoint mission pipelines: /autonomous reached the real
# executor, /missions reached a GraphExecutor whose execute_node hook defaulted
# to ``lambda n: True``. Promoting them to services means there is exactly one
# task-execution engine in the process and every surface shares it (R-002 P1).

def _make_task_executor(c: Any) -> Any:
    """Wire the executor to Model Intelligence's AdaptiveRouter (HOS-065).

    Before this, ``AdaptiveRouter.recommend()`` was reachable only through
    ``POST /models/recommend`` — a real, working advisory endpoint the
    Models Center calls, but one nothing in the actual mission/task
    pipeline ever consulted. ``_resolve_model()`` always fell back to the
    hardcoded ``default_model``, and the profiler's scores never moved
    because nothing fed it a real outcome (the only thing that did,
    ``BenchmarkScheduler``, fabricates every number with ``random.uniform``
    and doesn't even persist them — see its module docstring). Routing
    through ``mi_routes``' own module-level accessors (the same ones
    ``_make_model_intelligence`` adopts below) rather than constructing a
    second ``AdaptiveRouter`` keeps this the one shared instance the Models
    Center's HTTP surface also reads from, so a real task execution now
    shows up in ``/models/history`` and ``/models/performance`` too.
    """
    from backend.core.config import load_models_config
    from backend.execution.task_executor import RealTaskExecutor
    from backend.model_intelligence import routes as mi_routes
    from backend.model_intelligence.model_intelligence_models import ModelPerformanceRecord, TaskType

    # HOS-069: config/models.yaml's roles.*.vram_gb is HOS-065C's real,
    # measured VRAM footprint per model — not a guess. Loaded once here
    # (models.yaml is small and cached by load_models_config's lru_cache
    # anyway) into a flat model-tag -> vram_gb map for the admission check
    # below, decoupled from whichever router object picked the model.
    # A-18 : le **maximum** des rôles qui partagent un tag, pas le dernier
    # lu. Deux rôles peuvent déclarer le même tag avec deux chiffres — c'est
    # le cas de `swift` et `double_check` — et l'ordre du dictionnaire
    # déciderait alors lequel sert à réserver. Prendre le maximum rend
    # l'ordre sans effet et va dans le seul sens acceptable : retenir
    # parfois trop, jamais trop peu.
    # A-18 : le pire cas du tag, maximum des rôles qui le partagent — la
    # règle vit désormais dans `empreintes_par_tag` (§9.1), que
    # l'ordonnanceur de baux lit aussi : deux copies divergeraient au
    # premier rôle ajouté.
    from backend.runtime.execution_lease import empreintes_par_tag

    _vram_by_model: dict[str, float] = empreintes_par_tag(
        load_models_config().get("roles", {}))

    # T-29 remonté au routage : un modèle **mesuré** incapable de piloter
    # Hermes Agent est écarté avec sa raison, au lieu d'être choisi puis
    # remplacé par l'exécuteur. La garde de l'exécuteur reste en défense.
    _routeur = mi_routes._get_router()  # noqa: SLF001
    if hasattr(_routeur, "set_agentic_verdict"):
        _routeur.set_agentic_verdict(_agentic_capable_for)

    def _vram_gb_for(model: str) -> Optional[float]:
        """Real, benchmarked VRAM footprint for a resolved model tag
        (HOS-069). None for a tag with no matching role entry — the
        admission check is then a safe no-op for it rather than blocking on
        an invented number."""
        return _vram_by_model.get(model)

    def _max_vram_mb_now() -> int:
        """Real, currently-free VRAM (HOS-071 Phase A) — replaces the
        static 8192MB default every recommendation used to reason against
        regardless of the card's real size or what else is resident right
        now. Falls back to that same 8192 default if the resource manager
        can't report real numbers (GPU unavailable), unchanged prior
        behaviour."""
        resource_manager = c.get("resource_manager")
        if resource_manager is None:
            return 8192
        try:
            gpu = resource_manager.get_gpu_info()
            # A-15 : `occupation_mesuree` faux veut dire que
            # `vram_free_bytes` vaut 0 par prudence, pas que la carte est
            # pleine. Le lire tel quel ferait recommander le plus petit
            # modèle du catalogue au lieu du repli documenté.
            if (not gpu.available or gpu.vram_total_bytes <= 0
                    or not getattr(gpu, "occupation_mesuree", True)):
                return 8192
            # Le modèle que llama-server sert partira pour celui-ci : sa
            # place compte comme libre (`vram_liberable_octets`, 2026-10-07).
            from backend.runtime.execution_lease import vram_liberable_octets

            libre = gpu.vram_free_bytes + vram_liberable_octets()
            return max(0, int(min(libre, gpu.vram_total_bytes) / (1024 * 1024)))
        except Exception:
            return 8192

    def _task_type_hint(task: Any) -> Optional[str]:
        """The already-structured task type (HOS-070's TaskExecution.task_type,
        threaded from MissionNode.type) — a real, more precise signal than
        re-inferring one from keyword-matching the task's title text
        (HOS-071 Phase C). Empty/absent falls through to that same keyword
        inference, unchanged prior behaviour.

        **Traduit depuis HOS-150.** Le planificateur classe en
        `TaskCategory` (douze valeurs), le routeur raisonne en `TaskType`
        (dix). Mesure du 2026-08-22 : les deux vocabulaires ne se
        recouvraient que sur trois mots, et neuf categories sur douze
        etaient jetees — dont `implementation` et `testing`, celles qui
        portent le code. Le signal « reel et plus precis » que cette
        fonction annonce transmettre etait donc perdu a l'arrivee.

        Une categorie inconnue rend toujours `None`, et l'inference par
        mots-cles reprend la main : c'est le comportement d'avant, conserve
        pour ce qu'on ne sait pas traduire.
        """
        from backend.model_intelligence.correspondance_types import (
            type_du_routeur,
        )

        brut = getattr(task, "task_type", "") or None
        return type_du_routeur(brut) or brut

    # Une décision par tentative (chantier Intelligence, 2026-10-09).
    # `_model_for`, `_num_ctx_for`, `_runtime_for` et `_local_fallback_for`
    # relisent tous la **même** décision, construite et journalisée une fois
    # par `DecisionService` (HOS-2026-09-26 avait déjà unifié les trois
    # premiers ; le quatrième reclassait encore de son côté, et une reprise
    # partait avec le modèle de la seconde décision et le `num_ctx` de la
    # première). Le cache vit dans le service, par identité de tâche et
    # numéro de tentative.
    from backend.model_intelligence.context_budget import budget_contexte
    from backend.ral import routage_hybride as _routage

    def _budget_pour(task: Any) -> Any:
        """Le budget de contexte de la tâche, pièce par pièce — ce que
        l'exécuteur lui enverra. Les mêmes sources que `_build_messages`."""
        from backend.runtime.capacite_contexte import plancher

        parts = {"task": "\n".join(str(getattr(task, a, "") or "")
                                   for a in ("title", "description"))}
        for nom, source in (("mission_brief", _mission_brief_for),
                            ("upstream_results", _upstream_results_for),
                            ("contract", _livrables_pour),
                            ("memory", _journal_du_projet)):
            try:
                parts[nom] = source(task) or ""
            except Exception:  # une pièce illisible ne fait pas échouer la décision
                parts[nom] = ""
        # Skills et outils : leur coût estimé (`capabilities`), et un
        # forfait de 512 jetons par Skill inconnu du registre — jamais 0.
        from backend.model_intelligence import capabilities

        skills = list(getattr(task, "assigned_skills", []) or [])
        comptes: dict[str, int] = {}
        try:
            cout = capabilities.cout_des_skills(skills)
            comptes["skills"] = cout if cout is not None else 512 * len(skills)
            comptes["tools"] = capabilities.cout_des_outils() or 0
        except Exception:
            comptes["skills"] = 512 * len(skills)
        return budget_contexte(runtime_floor=plancher("hermes-agent"), parts=parts,
                               token_counts=comptes)

    def _ressources_au_moment(vram_mb: int) -> dict[str, Any]:
        resource_manager = c.get("resource_manager")
        etat: dict[str, Any] = {"vram_free_mb_used_for_routing": vram_mb}
        try:
            gpu = resource_manager.get_gpu_info() if resource_manager is not None else None
            if gpu is not None and gpu.available and getattr(gpu, "occupation_mesuree", True):
                etat.update({"vram_total_bytes": gpu.vram_total_bytes,
                             "vram_free_bytes": gpu.vram_free_bytes, "measured": True})
            else:
                etat["measured"] = False
        except Exception:
            etat["measured"] = False
        return etat

    def _preference_de_routage(task: Any) -> Any:
        """Ce que l'exécution a demandé pour son routage
        (`mission.metadata["routage"]`, posé par `/executions` pour une
        mission comme pour un objectif). Illisible : aucune préférence, dit."""
        from backend.ral import routage_hybride

        mission_id = getattr(task, "mission_id", "") or ""
        if not mission_id:
            return routage_hybride.Preference()
        try:
            from backend.mission.routes import get_mission_by_id

            mission = get_mission_by_id(mission_id)
            brut = ((getattr(mission, "metadata", None) or {}).get("routage")
                    if mission is not None else None)
            return routage_hybride.preference(brut)
        except Exception:  # noqa: BLE001
            logger.warning("préférence de routage illisible pour la mission %s : "
                           "politique par défaut", mission_id, exc_info=True)
            return routage_hybride.Preference()

    def _modele_epingle_par_factory(task: Any) -> str:
        """Le modèle qu'un rôle de la Software Factory s'est vu imposer, ou « ».

        Une reprise de tâche (`retries > 0`) cherche « un vrai autre modèle »
        (HOS-069). Pour un rôle de la Factory c'est un défaut : l'opérateur a
        choisi ce modèle par rôle, et la substitution muette est ce qui a fait
        relire par Qwen3.8-27B Q3 une revue réservée à gpt-oss-20b (travail
        fact_725123fcb182, 2026-10-22), 20 minutes de GPU tenues pendant que
        les trois autres revues attendaient une place. Le seul écart toléré
        est celui que `modele_demande` rend visible, jamais un échange fait
        en coulisse."""
        mission_id = getattr(task, "mission_id", "") or ""
        if not mission_id:
            return ""
        try:
            from backend.mission.routes import get_mission_by_id

            mission = get_mission_by_id(mission_id)
            meta = (getattr(mission, "metadata", None) or {}) if mission is not None else {}
            if not meta.get("factory_role"):
                return ""
            return str((meta.get("routage") or {}).get("modele") or "")
        except Exception:  # noqa: BLE001 — illisible : politique par défaut, comme `_preference_de_routage`
            logger.warning("modèle imposé par la Factory illisible pour la mission %s", mission_id, exc_info=True)
            return ""

    def _route_decision_for(task: Any, *, local_only: bool = False) -> Optional[Any]:
        title = getattr(task, "title", "") or ""
        if not title:
            return None
        service = mi_routes._get_decision_service()  # noqa: SLF001
        deja = service.cached_for_task(task, local_only=local_only)
        if deja is not None:
            return deja
        try:
            budget = _budget_pour(task)
            vram = _max_vram_mb_now()
            return service.decide_for_task(
                task, max_vram_mb=vram, task_type_hint=_task_type_hint(task),
                # Smoke test 2026-10-07 : en local, c'est Hermes Agent qui
                # exécute (HOS-142 fait de tout non-choix `hermes-agent`) —
                # son plancher de contexte est donc une contrainte du
                # routage. Le budget y ajoute ce que la tâche apporte.
                contexte_requis=budget.required, runtime_cible="hermes-agent",
                modele_prefere=_modele_du_plan(task), budget=budget.to_dict(),
                local_only=local_only, resources=_ressources_au_moment(vram),
                # Routage hybride (2026-10-16) : la politique de l'opérateur
                # et la préférence de l'exécution. Elles peuvent interdire
                # ou préférer le cloud ; le classement reste au routeur.
                routage=(_routage.politique(), _preference_de_routage(task)),
            )
        except Exception:
            # HOS-242 : le décideur a échoué. `None` laisse l'exécuteur sur
            # son défaut — un repli légitime, mais qui doit se voir : sans
            # cette ligne, un routeur en panne et un routeur sans
            # préférence rendaient exactement la même chose.
            logger.warning("le routeur n'a pas su décider pour %r — les "
                           "défauts de l'exécuteur serviront", title[:80],
                           exc_info=True)
            return None

    def _modele_du_plan(task: Any) -> Optional[str]:
        """Le modèle que le planificateur a choisi pour ce nœud.

        `MissionNode.preferred_runtime` porte un **tag de modèle**
        (`RuntimeRecommendation.model_name`). Il voyageait dans
        `assigned_runtime`, que l'assignation du coordinateur réécrit avant
        l'exécution : le modèle du plan était perdu en route (2026-10-07).
        Il a désormais son champ, `TaskExecution.modele_prefere`. Seul un
        tag que le routeur connaît compte : un nom de runtime n'est pas un
        modèle.
        """
        tag = (getattr(task, "modele_prefere", "") or "").strip()
        if not tag:
            return None
        try:
            profil = mi_routes._get_router()._profiler.get_profile(tag)  # noqa: SLF001
        except Exception:  # noqa: BLE001 — sans profil lisible, pas de préférence
            return None
        return tag if profil is not None else None

    def _model_for(task: Any) -> Optional[str]:
        # Un modèle nommé pour l'exécution l'emporte — c'est un choix de
        # l'opérateur. Local, l'exécuteur vérifie encore qu'il sait porter
        # l'agent (`_modele_pour_l_agent`) ; cloud, les portes de
        # `cloud_par_agent` décident s'il peut servir.
        epingle = _modele_epingle_par_factory(task)
        if epingle:
            return epingle
        pref = _preference_de_routage(task)
        if pref.modele and int(getattr(task, "retries", 0) or 0) == 0:
            return pref.modele
        decision = _route_decision_for(task)
        return (decision.model_id or None) if decision is not None else None

    def _num_ctx_for(task: Any) -> Optional[int]:
        """The chosen model's own operational context window (HOS-065C —
        config/models.yaml's roles.*.num_ctx, set from real benchmark data),
        not the one global default every call used to fall back to
        regardless of which model answered it. Reads the same decision
        _model_for already produced (see _route_decision_for above) rather
        than re-deciding."""
        decision = _route_decision_for(task)
        return (decision.num_ctx or None) if decision is not None else None

    def _runtime_for(task: Any) -> Optional[str]:
        """Which runtime AdaptiveRouter actually chose for this task
        (HOS-066C) — "openrouter" only when its cloud escalation gate said
        yes (no local model viable / task opted in, Aegis authorized, real
        quota available); anything else runs local exactly as before this
        existed. Reads the same decision _model_for already produced (see
        _route_decision_for above) rather than re-deciding."""
        if _modele_epingle_par_factory(task):
            return "hermes-agent"
        pref = _preference_de_routage(task)
        if pref.modele and int(getattr(task, "retries", 0) or 0) == 0:
            # Cloud nommé : « openrouter » même sans clé, pour que
            # l'arbitrage dise que la montée est impossible et que la
            # politique de repli décide (local, ou arrêt expliqué).
            return "openrouter" if _routage.modele_explicite_cloud(pref) else "hermes-agent"
        decision = _route_decision_for(task)
        if decision is None:
            return None
        title = getattr(task, "title", "") or ""
        try:
            runtime = decision.runtime.value
            # HOS-226 : la question posée est « ce runtime est-il un
            # fournisseur cloud configuré ? », pas « s'appelle-t-il
            # openrouter ? ». Un fournisseur recommandé mais **non
            # configuré** retombe sur l'agent local, ce que la
            # comparaison littérale ne faisait pas : elle rendait
            # « openrouter » même sans clé, et l'exécuteur découvrait
            # l'absence plus loin.
            from backend.ral import fournisseurs as _cloud

            if _cloud.disponible(runtime):
                return runtime
            # HOS-242 : le repli distant → local est **autorisé** — sans
            # lui, toute mission échouerait sur une installation sans clé,
            # qui est le défaut mesuré. Mais autorisé n'est pas silencieux :
            # jusqu'ici le choix du routeur était défait sans qu'une seule
            # ligne le dise, et le registre inscrivait quand même le
            # runtime demandé. L'opérateur croyait avoir payé du cloud.
            if runtime and runtime != "hermes-agent":
                logger.warning(
                    "routage : %r recommandé pour %r mais non configuré — "
                    "repli sur l'agent local", runtime, title[:80])
            return "hermes-agent"
        except Exception:
            # Le routeur lui-même a échoué : `None` laisse l'exécuteur sur
            # son défaut. Le taire ferait passer une panne du décideur pour
            # une absence de préférence.
            logger.warning("le routeur n'a pas su choisir de runtime pour "
                           "%r — l'exécuteur retombe sur son défaut",
                           title[:80], exc_info=True)
            return None

    def _local_fallback_for(task: Any) -> Optional[str]:
        """Un modèle **local** pour reprendre (HOS-066C, HOS-069).

        Sur une reprise (`retries > 0`), c'est la décision de cette
        tentative — déjà locale, et qui écarte le modèle qui vient
        d'échouer : `_num_ctx_for` relit la même, le contexte suit donc le
        modèle. Après un échec cloud au premier essai, une décision de repli
        locale, liée à la première dans le journal."""
        if _modele_epingle_par_factory(task):
            return None
        decision = _route_decision_for(
            task, local_only=int(getattr(task, "retries", 0) or 0) == 0)
        if decision is None:
            # Sans modèle de secours, une reprise repart sur celui qui vient
            # d'échouer. C'est visible et discutable ; le taire ne l'était pas.
            logger.warning("aucun modèle local de secours pour %r — une "
                           "reprise repartirait sur le même modèle",
                           (getattr(task, "title", "") or "")[:80])
            return None
        return decision.model_id or None

    def _record_feedback(task: Any, model: str, duration_ms: float,
                         tokens_used: int, success: bool,
                         cause: str = "", details: Optional[dict] = None) -> None:
        """HOS-231 : la cause voyage jusqu'au profileur — et désormais
        jusqu'au journal des décisions (chantier Intelligence).

        `DecisionService.record_outcome` rattache le résultat à **sa**
        décision, met à jour le profileur, les mesures par configuration,
        le regret et le graphe. Une exécution sans décision journalisée
        (routeur en panne, tâche sans titre) nourrit le profileur seul,
        comme avant : rien n'est inventé pour elle.
        """
        if not model:
            return
        router = mi_routes._get_router()  # noqa: SLF001
        # HOS-2026-09-27 (chantier Laya) : le même `task_type_hint` que la
        # décision elle-même — sinon l'historique de performance est indexé
        # par un type parfois différent de celui réellement servi.
        hint = _task_type_hint(task)
        try:
            task_type = TaskType(hint) if hint else router._infer_task_type(  # noqa: SLF001
                getattr(task, "title", "") or "")
        except ValueError:
            task_type = router._infer_task_type(getattr(task, "title", "") or "")  # noqa: SLF001
        details = dict(details or {})
        enregistre = None
        try:
            enregistre = mi_routes._get_decision_service().record_outcome(  # noqa: SLF001
                task, executed_model=model, success=success, duration_ms=duration_ms,
                completion_tokens=tokens_used, cause=cause,
                runtime_id=str(details.get("runtime_id") or ""), details=details,
                task_type=task_type)
        except Exception:
            logger.warning("résultat non rattaché à sa décision", exc_info=True)
        if enregistre is None:
            mi_routes._get_profiler().update_performance(ModelPerformanceRecord(  # noqa: SLF001
                model_id=model,
                task_type=task_type,
                duration_ms=round(duration_ms),
                tokens_used=tokens_used,
                success=success,
                error_type=cause,
            ))
        # Runtime Intelligence (HOS-037) apprend la santé et le coût des
        # **runtimes** ; elle ne choisit pas de modèle — c'est le routeur.
        # Rien ne la nourrissait : ses scores et `/runtime/intelligence/*`
        # restaient vides quel que soit le nombre de tâches servies.
        runtime_id = str(details.get("runtime_id") or "")
        if runtime_id:
            try:
                c.get("runtime_intelligence").on_runtime_completed(
                    runtime_id=runtime_id, model_name=model, task_type=task_type.value,
                    duration_ms=float(duration_ms or 0.0), success=success,
                    resource_cost={k: v for k, v in (details.get("ressources") or {}).items()
                                   if isinstance(v, (int, float))})
            except Exception:
                logger.debug("runtime intelligence non nourrie", exc_info=True)

    def _record_runtime_health(runtime_id: str, duration_ms: float, success: bool) -> None:
        """Feeds the RAL runtime registry's health monitor (HOS-072) — the
        real source GET /api/v1/runtimes reads for its metrics/health
        fields. Before this, nothing outside the SDS module's own routes
        ever called record_execution(), so every runtime's metrics stayed
        permanently empty regardless of how many real tasks it served."""
        from backend.sds.runtime import get_runtime_health_monitor

        get_runtime_health_monitor().record_execution(
            runtime_id, latency_ms=round(duration_ms), success=success,
        )

    return RealTaskExecutor(
        on_event=_dispatcher(c, "task_executor"),
        model_for=_model_for,
        on_execution=_record_feedback,
        on_runtime_result=_record_runtime_health,
        num_ctx_for=_num_ctx_for,
        cloud_chat=_make_cloud_chat(),
        # §9.4 : une tâche routée au cloud passe par Hermes Agent.
        cloud_par_l_agent=True,
        runtime_for=_runtime_for,
        local_fallback_for=_local_fallback_for,
        repli_local_for=lambda _task: _routage.politique().repli_local,
        resource_manager=c.get("resource_manager"),
        vram_gb_for=_vram_gb_for,
        workspace_project_for=_workspace_project_for,
        mission_brief_for=_mission_brief_for,
        upstream_results_for=_upstream_results_for,
        livrables_pour=_livrables_pour,
        perimetre_pour=_perimetre_pour,
        journal_pour=_journal_du_projet,
        connaissances_pour=_connaissances_pour,
        relais_pour=_relais_pour,
        agentic_capable_for=_agentic_capable_for,
    )


def _relais_pour(task: Any) -> Any:
    """Le relais de contexte de cette tâche, ou None (HOS-229).

    Il porte ce que les quatre closures voisines ne portent pas : le
    **contrat** — ce qui doit être vrai à la fin — et les **preuves** de
    vérification. HOS-221 avait créé les deux et vérifié depuis : rien
    n'écrivait la colonne `contrat` du registre, rien ne l'y relisait, et
    le modèle chargé de satisfaire des critères ne les voyait donc pas.

    Rend `None` quand aucun contrat n'a été déposé — ce qui est le cas
    général aujourd'hui, **rien ne dérivant un contrat d'un objectif en
    prose**. Le chemin attend son appelant plutôt que d'inventer des
    critères que personne n'a écrits.
    """
    mission_id = getattr(task, "mission_id", "") or ""
    if not mission_id:
        return None
    try:
        from backend.mission.relais import Relais
        from backend.runs.contrat import Contrat
        from backend.runs.registre import Registre

        runs = Registre().de_la_mission(mission_id)
        if not runs:
            return None
        # Le plus récent : une reprise porte le contrat de la mission,
        # pas celui d'une tentative périmée.
        run = runs[-1]
        if not run.contrat:
            return None
        return Relais(mission=mission_id, run=run.identifiant,
                      objectif=run.objectif, workspace=run.workspace,
                      contrat=Contrat.from_json(run.contrat))
    except Exception:
        logger.debug("relais de contexte indisponible pour %s", mission_id,
                     exc_info=True)
        return None


def _workspace_project_for(task: Any) -> Optional[tuple[str, str]]:
    """Workspace/Filesystem tool layer: resolves task.mission_id's Mission
    -> context.project_id -> an ACTIVE, validation_status="valid" Project
    -> (project_id, root_path), or None (no real filesystem tools for
    this task — prior behavior, unchanged). Delegates to
    projects.store.authorized_root, the repo's single implementation of
    "does this project grant disk access right now", so a task isn't
    offered tools Aegis would just refuse — a UX choice, not the security
    boundary; file_tools re-checks independently regardless of what this
    returns. The rule used to be spelled out here in full, and again in
    conversation/routes.py (HOS-292)."""
    mission_id = getattr(task, "mission_id", "") or ""
    if not mission_id:
        return None
    try:
        from backend.mission.routes import get_mission_by_id
        mission = get_mission_by_id(mission_id)
    except Exception:
        return None
    if mission is None:
        return None
    project_id = mission.context.project_id
    if not project_id:
        return None
    from backend.projects.store import authorized_root
    root_path = authorized_root(project_id)
    if not root_path:
        return None
    return (project_id, root_path)


def _mission_brief_for(task: Any) -> Optional[str]:
    """The Mission's own objective, for a task that only knows its node title.

    TaskDecomposer routinely produces generic node titles ("Create test
    file", "Verify file contents") and leaves node.description empty, so a
    task built from one carries no trace of what was actually asked. Live
    proof (HOS-085): a mission whose objective named the file, its three
    lines and the verification step reached Hermes Agent as nothing but
    ``Task: Create test file`` — the agent had no filename and no content
    to work from, wandered outside the workspace, and the mission still
    reported 4/4 completed. Passing the objective alongside the node title
    is what makes a decomposed task actionable at all.
    """
    mission_id = getattr(task, "mission_id", "") or ""
    if not mission_id:
        return None
    try:
        from backend.mission.routes import get_mission_by_id
        mission = get_mission_by_id(mission_id)
    except Exception:
        return None
    if mission is None:
        return None
    # objective first, then description: POST /missions maps them from two
    # separate payload fields and the Mission Center's create form only ever
    # fills "description", so a mission built from the UI has an empty
    # objective. mission/routes.py makes the same substitution in both
    # directions already (``mission.objective or mission.title``).
    for attr in ("objective", "description"):
        value = (getattr(mission, attr, "") or "").strip()
        if value:
            return value
    return None


def _connaissances_pour(task: Any, destination: str = "local") -> Optional[str]:
    """Le paquet de connaissances d'une tâche (Knowledge, 2026-10-16).

    La requête est ce que la tâche cherche à faire — son titre et l'objectif
    de sa mission ; la portée, le projet de la mission (ce projet et le
    global, jamais les autres). Une tâche routée au cloud ne reçoit pas le
    vault personnel de l'opérateur. La qualification des modèles ne passe
    pas par cet exécuteur (adaptateur `cas_hermes`) : ses mesures ne sont
    pas touchées."""
    from backend.knowledge import instance
    from backend.knowledge.compilateur import compiler

    mission_id = getattr(task, "mission_id", "") or ""
    projet = None
    if mission_id:
        try:
            from backend.mission.routes import get_mission_by_id

            mission = get_mission_by_id(mission_id)
            projet = getattr(getattr(mission, "context", None), "project_id", None) or None
        except Exception:
            projet = None
    # Banc du 2026-11-06 : tous les rôles d'un travail sans projet recevaient 3 000 caractères sans rapport avec lui (la table
    # de routage du jour), plus un calcul d'embedding par rôle. Banc du 2026-11-07 : avec un projet, la portée « global » restait,
    # et le diagnostic d'un module Node lisait des tableaux de qualification de modèles. La Factory a sa mémoire, limitée au
    # projet (`factory/memoire.py`).
    if _role_factory_de(task):
        return None
    requete = " ".join(filter(None, [str(getattr(task, "title", "") or ""),
                                     (_mission_brief_for(task) or "")[:300]]))
    svc = instance.service()
    texte, _rapport = compiler(requete, projet=projet, destination=destination,
                               graphe=getattr(svc, "graphe", None))
    return texte or None


def _role_factory_de(task: Any) -> str:
    """Le rôle de la Software Factory que porte la mission de `task`, ou « ».

    Un rôle de la Factory ne relit pas le journal du projet : la Factory lui donne déjà les changements
    mesurés et le diff de son travail. Rejeu fact_5fc1b42e3c38 (2026-10-22) : UI_REVIEW recevait les six
    dernières entrées — celles des rôles précédents du même travail, dont « Rien n'a été mesuré » pour
    chaque revue — et la consigne « Ce qui y figure a réellement eu lieu. Ne le refais pas », qu'une
    réparation n'a pas à lire."""
    mission_id = getattr(task, "mission_id", "") or ""
    if not mission_id:
        return ""
    try:
        from backend.mission.routes import get_mission_by_id

        mission = get_mission_by_id(mission_id)
        meta = (getattr(mission, "metadata", None) or {}) if mission is not None else {}
        return str(meta.get("factory_role") or "")
    except Exception:  # noqa: BLE001 — illisible : le journal reste lu, comme avant
        return ""


def _journal_du_projet(task: Any) -> Optional[str]:
    """Ce que les missions précédentes ont réellement fait ici (HOS-123).

    Le contexte amont (HOS-121) et le manifeste (HOS-122) font tenir une
    mission ensemble ; ils s'évaporent avec elle. Un cahier des charges de
    quarante sections se fait en quarante missions, et jusqu'ici la
    douzième repartait aveugle.

    Le journal ne contient **que des mesures** — diff du workspace, verdict
    du manifeste, verdict des tests — jamais le récit d'un modèle. C'est la
    condition pour qu'il puisse être relu comme un fait plutôt que comme un
    souvenir : le §4 du cahier Projets360 interdit de compléter par
    supposition, et une mémoire fabriquée ferait durer l'invention d'une
    mission à l'autre.

    `None` = premier passage sur ce projet. C'est une information, et elle
    diffère de « les missions précédentes n'ont rien fait ».
    """
    workspace = _workspace_project_for(task)
    if workspace is None or _role_factory_de(task):
        return None
    try:
        from backend.mission import journal
        entrees = journal.relire(workspace[1])
    except Exception:
        return None
    if not entrees:
        return None
    return (
        "Missions précédentes sur ce projet (mesuré : diff du disque, "
        "manifeste, tests — pas le récit d'un modèle) :\n\n" + entrees
        + "\n\nCe qui y figure a réellement eu lieu. Ne le refais pas ; "
          "si tu as besoin d'un fichier qui y est nommé, lis-le."
    )


#: How much of each upstream node's summary travels forward. Node summaries
#: are already capped at 500 chars where they are written
#: (mission/node_execution.py); this second cap exists because a node can
#: have several dependencies and the total is what has to stay small enough
#: not to crowd out the task's own instructions on a 64k model.
_UPSTREAM_SUMMARY_CHARS = 400
_UPSTREAM_MAX_NODES = 6


def _upstream_results_for(task: Any) -> Optional[str]:
    """What the tasks this one depends on actually produced (HOS-105).

    Until now a task received the mission objective and its own title and
    nothing else: ``mark_completed`` set a status and a timestamp, and
    ``result_summary`` — written on every node — was never read by anyone.
    Every task therefore started from zero and had to rediscover the ground,
    which is why a decomposed mission behaved like a set of unrelated
    one-shot prompts rather than a plan.

    Text, deliberately, not a model's internal state. A summary survives the
    model being swapped between two tasks, which is the whole point: the
    catalogue work that follows routes different tasks to different models,
    and anything carried as KV cache or a provider-specific session would
    evaporate at exactly that moment.

    Only *direct* dependencies, and only their summaries. Walking the whole
    transitive history would reproduce the 64k wall documented in CLAUDE.md
    — the one where tool schemas get truncated and the agent answers that it
    has no tools.
    """
    mission_id = getattr(task, "mission_id", "") or ""
    # `node_id` d'abord, et c'est tout l'enjeu (HOS-121). Ce code lisait
    # `task_id` en premier ; `node_execution.py` le construit comme
    # `f"{node.node_id}-task"`, si bien que la recherche portait sur
    # `"n2-task"`, ne correspondait à aucun nœud, et rendait `None`. La
    # section « ce que tes dépendances ont produit » n'a donc jamais été
    # ajoutée à un prompt sur le chemin réel : chaque tâche repartait de
    # zéro, exactement le défaut que HOS-105 croyait avoir corrigé.
    #
    # `task_id` reste en secours pour les appelants qui ne portent que lui,
    # mais il ne passe plus devant l'identifiant qui désigne vraiment le
    # nœud.
    node_id = getattr(task, "node_id", "") or getattr(task, "task_id", "") or ""
    if not mission_id or not node_id:
        return None
    try:
        from backend.mission.routes import get_mission_by_id
        mission = get_mission_by_id(mission_id)
    except Exception:
        return None
    if mission is None:
        return None

    node = next((n for n in mission.nodes if n.node_id == node_id), None)
    if node is None or not getattr(node, "depends_on", None):
        return None

    by_id = {n.node_id: n for n in mission.nodes}
    lines: list[str] = []
    for dependency_id in list(node.depends_on)[:_UPSTREAM_MAX_NODES]:
        upstream = by_id.get(dependency_id)
        if upstream is None:
            continue
        summary = (getattr(upstream, "result_summary", "") or "").strip()
        if not summary:
            # A dependency that produced no summary is still worth naming:
            # "this ran and told us nothing" is different from "this never
            # existed", and a task that knows the difference can decide to
            # go and look.
            summary = "(aucun résumé)"
        title = (getattr(upstream, "title", "") or dependency_id).strip()
        lines.append(f"- {title} : {summary[:_UPSTREAM_SUMMARY_CHARS]}")

    return "\n".join(lines) if lines else None


def _livrables_pour(task: Any) -> Optional[str]:
    """Qui écrit quoi, dans cette mission (HOS-122).

    Mesuré sur l'essai Projets360 : deux tâches ont produit
    `test_identity_model.py` et `tests/test_identity_model.py`. Même nom de
    base — `pytest` échoue à la collecte — et le second appelait
    `User("user_001", "auth_uid_123")` face à un `User.__init__` qui exige
    un `email`. Il avait été écrit **sans jamais lire le module qu'il
    teste**, parce que rien dans la mission ne disait que ce module
    existait ni qui l'avait écrit.

    Corriger le contexte amont (HOS-121) a fait converger le *code* — un
    seul module d'identité au lieu de quatre. Mais l'amont ne remonte que
    les dépendances **directes** : deux tâches sœurs, sans lien entre
    elles, restent aveugles l'une à l'autre. Le manifeste, lui, est la
    photo complète.

    Ce que ce texte ne fait pas : interdire. Une tâche qui a besoin d'un
    fichier non déclaré doit pouvoir l'écrire — refuser produirait de faux
    échecs, et ce dépôt a payé cinq fois pour apprendre qu'un faux échec
    coûte autant qu'un faux succès. On informe, précisément ; on ne bloque
    pas.
    """
    mission_id = getattr(task, "mission_id", "") or ""
    node_id = getattr(task, "node_id", "") or getattr(task, "task_id", "") or ""
    if not mission_id or not node_id:
        return None
    try:
        from backend.mission.routes import get_mission_by_id
        mission = get_mission_by_id(mission_id)
    except Exception:
        return None
    if mission is None:
        return None

    miens: list[str] = []
    autres: list[str] = []
    for noeud in mission.nodes:
        declares = list(getattr(noeud, "expected_outputs", None) or [])
        if not declares:
            continue
        if noeud.node_id == node_id:
            miens.extend(declares)
        else:
            titre = (getattr(noeud, "title", "") or noeud.node_id).strip()
            autres.extend(f"{chemin} (tâche « {titre} »)" for chemin in declares)

    if not miens and not autres:
        # Aucune tâche n'a déclaré de livrable : le planificateur n'en a
        # pas produit. Une section vide dans le prompt dirait « il n'y a
        # rien à écrire », ce qui est faux.
        return None

    lignes: list[str] = []
    if miens:
        lignes.append("Les fichiers de cette tâche :\n"
                      + "\n".join(f"- {c}" for c in miens))
    if autres:
        lignes.append(
            "Fichiers qui appartiennent à d'autres tâches de cette mission. "
            "Ne les crée pas, ne les réécris pas, et n'en crée pas de "
            "variante sous un autre nom. S'ils existent déjà, lis-les "
            "plutôt que de deviner ce qu'ils contiennent :\n"
            + "\n".join(f"- {c}" for c in autres[:_LIVRABLES_MAX_AUTRES]))
    return "\n\n".join(lignes)


def _perimetre_pour(task: Any) -> dict[str, str]:
    """Les fichiers déclarés par les **autres** tâches de la mission, et le
    titre de chacune — ce que le garde de workspace interdit de réécrire en
    entier pendant le tour de cette tâche-ci.

    Mission Pong du 2026-10-08 : le manifeste disait déjà « ces fichiers
    appartiennent à d'autres tâches, ne les réécris pas » (`_livrables_pour`).
    Ornith l'a reçu et a réécrit `MainActivity.kt` et `PongView.kt` de
    mémoire, dans leur version d'origine, effaçant une correction faite
    quatre minutes plus tôt. Une consigne ignorée ne protège rien ; le garde,
    lui, s'applique. `{}` sans manifeste : rien n'est interdit.
    """
    mission_id = getattr(task, "mission_id", "") or ""
    node_id = getattr(task, "node_id", "") or getattr(task, "task_id", "") or ""
    if not mission_id or not node_id:
        return {}
    try:
        from backend.mission.routes import get_mission_by_id
        mission = get_mission_by_id(mission_id)
    except Exception:
        return {}
    if mission is None:
        return {}
    miens = {c for n in mission.nodes if n.node_id == node_id
             for c in (getattr(n, "expected_outputs", None) or [])}
    autres: dict[str, str] = {}
    for noeud in mission.nodes:
        if noeud.node_id == node_id:
            continue
        titre = (getattr(noeud, "title", "") or noeud.node_id).strip()
        for chemin in getattr(noeud, "expected_outputs", None) or []:
            # Un fichier que cette tâche déclare aussi reste le sien.
            if chemin not in miens:
                autres.setdefault(chemin, titre)
    return autres


#: Au-delà, la liste chasse les instructions de la tâche hors du prompt —
#: le mur des 64k documenté dans CLAUDE.md, où les schémas d'outils sont
#: tronqués et l'agent répond qu'il n'a pas d'outils.
_LIVRABLES_MAX_AUTRES = 20


def _empreinte_du_magasin() -> tuple:
    """De quoi invalider le cache quand une sonde vient d'ecrire (G-14).

    Le cache disait « the answer only changes when the model itself is
    replaced ». C'est faux depuis qu'une sonde peut ecrire un verdict : le
    magasin change sans que le modele change, et un backend deja lance
    servait `None` jusqu'a son redemarrage. La preuve etait persistante et
    n'atteignait pas le predicat — exactement le maillon que G-14 devait
    fermer.

    L'empreinte est celle du fichier, pas son contenu : un `stat` par
    question posee une fois par tache, contre une relecture JSON.
    Un magasin absent rend `()`, qui est une valeur de cle comme une autre —
    « pas de mesure » se memoise aussi.
    """
    try:
        from backend.model_intelligence.agentic_probe import _probe_store_path

        etat = _probe_store_path().stat()
        return (etat.st_mtime_ns, etat.st_size)
    except Exception:
        return ()


def _agentic_capable_for(model_id: str) -> Optional[bool]:
    """Cf. `_agentic_capable_cached` — l'empreinte du magasin fait la cle."""
    return _agentic_capable_cached(model_id, _empreinte_du_magasin())


@lru_cache(maxsize=64)
def _agentic_capable_cached(model_id: str, _empreinte: tuple) -> Optional[bool]:
    """Can this model actually drive Hermes Agent's loop (HOS-088)?

    Asks Ollama's own ``/api/show`` for the model's declared capabilities and
    parameter count, then lets ModelProfile.agentic_capable apply the policy.
    Returns None when the model is unknown or Ollama is unreachable, which
    the caller treats as "not proven" rather than "yes" — handing Hermes a
    brain that cannot call tools produces a mission that reports success and
    accomplishes nothing, the exact failure HOS-085 chased down.

    Cached, mais **pas** sur le seul nom du modele : `_empreinte` porte
    l'etat du magasin de sondes, si bien qu'un verdict fraichement mesure
    invalide l'entree sans qu'on redemarre le processus. Ne pas appeler
    directement : passer par `_agentic_capable_for`.

    Llama.cpp primaire / Ollama en repli : un tag catalogué côté llama.cpp
    répond via `local_models.capabilities` (déclaration dérivée du
    catalogue, voir son docstring — llama.cpp n'a pas d'équivalent à
    `/api/show`) ; tout autre tag retombe sur Ollama.
    """
    from backend.model_intelligence.model_intelligence_models import ModelProfile
    from backend.runtime.local_models import capabilities as llamacpp_capabilities

    llamacpp_caps = llamacpp_capabilities(model_id)
    if llamacpp_caps is not None:
        capabilities = ["tools"] if llamacpp_caps["declares_tools"] else []
        parameters_b = llamacpp_caps["parameters_b"]
        supported_context = llamacpp_caps["supported_context"] or 0
        chat_capable = llamacpp_caps["chat_capable"]
    else:
        try:
            import httpx

            from backend.core.config import get_settings

            base = get_settings().ollama_api_url.rstrip("/")
            with httpx.Client(timeout=10.0) as client:
                response = client.post(f"{base}/api/show", json={"model": model_id})
                response.raise_for_status()
                payload = response.json()
        except Exception:
            logger.debug("agentic capability probe failed for %r", model_id, exc_info=True)
            return None

        capabilities = [str(c).lower() for c in (payload.get("capabilities") or [])]
        details = payload.get("details") or {}
        raw_size = str(details.get("parameter_size") or "").strip().upper()
        try:
            parameters_b = (float(raw_size.rstrip("B")) if raw_size.endswith("B")
                            else float(raw_size.rstrip("M")) / 1000.0 if raw_size.endswith("M")
                            else 0.0)
        except ValueError:
            parameters_b = 0.0

        # What the weights support, from the model's own metadata.
        info = payload.get("model_info") or {}
        supported_context = next(
            (int(v) for k, v in info.items()
             if k.endswith(".context_length") and isinstance(v, int)), 0,
        )
        chat_capable = "embedding" not in capabilities
    # A real measured run outranks every other signal (HOS-095). None until
    # the model has been probed, which leaves the size/context heuristic in
    # charge rather than assuming an answer.
    try:
        from backend.model_intelligence.agentic_probe import measured_success_for
        measured = measured_success_for(model_id)
    except Exception:
        measured = None

    served, offload = _runtime_footprint_for(model_id)
    if llamacpp_caps is not None:
        # Smoke test 2026-10-07. Pour un tag llama.cpp, la fenêtre que
        # l'agent recevra n'est pas celle du profil chargé à cet instant :
        # l'exécuteur la porte à l'exigence de l'agent, bornée par le
        # catalogue (`capacite_contexte.evaluer`). Lire le profil courant
        # rendait « inconnu » pour tout modèle non chargé — et T-29
        # conservait alors `lightonocr-2-1b` (8 192 au plus) pour une tâche
        # agentique ; il pouvait aussi disqualifier `lfm2.5-2.6b-125k`
        # chargé à 32 768 pour son rôle, alors qu'il en sert 128 000.
        from backend.runtime.capacite_contexte import evaluer

        servi = evaluer(model_id, ModelProfile.AGENTIC_MIN_CONTEXT)
        served = servi.num_ctx if servi.compatible else servi.disponible
    profile = ModelProfile(
        model_id=model_id,
        name=model_id,
        parameters_b=parameters_b,
        context_window=supported_context or 4096,
        served_context=served,
        cpu_offload_bytes=offload,
        measured_agentic_success=measured,
        declares_tools="tools" in capabilities,
        # An embedding model is not a chat model, however it advertises
        # itself — qwen3-embedding:0.6b reports "tools" over Ollama.
        # llama.cpp branch: chat_capable comes from local_models.capabilities
        # above, which is always True for a catalogued tag (embedding-only
        # entries are marked unavailable there, never surfaced as chat).
        chat_capable=chat_capable,
    )
    # T-29 : trois états, plus deux (G-12).
    #
    # `ModelProfile.agentic_capable` rend un **booléen** et écrase donc la
    # différence entre « mesuré incapable » et « jamais mesuré ». Les deux
    # devenaient `False`, et l'appelant substituait dans les deux cas.
    #
    # Mesuré sur ce dépôt : **aucun** des six modèles du catalogue n'est
    # disqualifié — tous passent chat, outils, paramètres, débordement et
    # contexte servi. Ils sont simplement **non sondés**, le repli compris.
    # « Substituer un repli connu-bon » remplaçait donc un inconnu par un
    # autre inconnu, en perdant au passage le seul signal mesuré
    # disponible : la note par type de tâche du routeur.
    #
    # `None` veut dire « on ne sait pas » et n'autorise plus, à lui seul, à
    # défaire une décision. Ce qu'un disqualifieur écarte reste `False` :
    # celui-là est une preuve négative, pas une absence de preuve.
    if profile.agentic_disqualifie:
        return False
    return profile.measured_agentic_success


def _runtime_footprint_for(model_id: str) -> tuple[Optional[int], Optional[int]]:
    """(served_context, cpu_offload_bytes) for a currently-loaded model.

    ``/api/ps`` reports both the context a model was given and how much of it
    fits in VRAM. The gap between ``size`` and ``size_vram`` is the number
    that decides usability on fixed hardware (HOS-096): devstral at 65536
    needs 25.52 GB and leaves 10.75 GB on CPU on a 16 GB card. It answers
    normally, so nothing errors — it just takes ~300s per task and calls
    tools erratically, which reads as an unreliable *model* until you look.

    Returns (None, None) when the model is not resident: nothing has been
    served, so there is nothing to measure.

    Llama.cpp primaire / Ollama en repli : `LlamaServerManager.current_profile`
    est une lecture locale, synchrone, sans I/O — pas de pont asyncio à
    construire pour une fonction elle-même synchrone. Pas de répartition
    VRAM/CPU par modèle côté llama.cpp comme le fait Ollama (`size` vs
    `size_vram`) : l'occupation réelle est celle de la machine entière
    (voir CLAUDE.md, R-6), donc `offload` reste `None` — non mesuré,
    jamais 0.
    """
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    llamacpp_profile = get_llamacpp_server_manager().current_profile
    if llamacpp_profile is not None and llamacpp_profile.tag == model_id:
        return (llamacpp_profile.context, None)

    try:
        import httpx

        from backend.core.config import get_settings

        base = get_settings().ollama_api_url.rstrip("/")
        with httpx.Client(timeout=5.0) as client:
            running = client.get(f"{base}/api/ps").json().get("models") or []
    except Exception:
        return (None, None)
    for entry in running:
        name = str(entry.get("name") or "")
        if name == model_id or name.split(":")[0] == model_id.split(":")[0]:
            served = entry.get("context_length")
            total, vram = entry.get("size"), entry.get("size_vram")
            offload = (max(0, int(total) - int(vram))
                       if isinstance(total, int) and isinstance(vram, int) else None)
            return (int(served) if isinstance(served, int) and served > 0 else None, offload)
    return (None, None)


def _served_context_for(model_id: str) -> Optional[int]:
    """What Ollama is actually handing out for a currently-loaded model.

    ``/api/ps`` reports the context a loaded model was given, which is the
    number that matters and is routinely far below what the weights
    support: the OpenAI-compatible ``/v1`` endpoint Hermes Agent uses
    carries no num_ctx, so Ollama applies its own default
    (``OLLAMA_CONTEXT_LENGTH``). Returns None when the model is not
    resident — nothing has been served yet, so there is nothing to judge.

    Llama.cpp primaire / Ollama en repli : voir `_runtime_footprint_for`,
    même raisonnement.
    """
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    llamacpp_profile = get_llamacpp_server_manager().current_profile
    if llamacpp_profile is not None and llamacpp_profile.tag == model_id:
        return llamacpp_profile.context

    try:
        import httpx

        from backend.core.config import get_settings

        base = get_settings().ollama_api_url.rstrip("/")
        with httpx.Client(timeout=5.0) as client:
            running = client.get(f"{base}/api/ps").json().get("models") or []
    except Exception:
        return None
    for entry in running:
        name = str(entry.get("name") or "")
        if name == model_id or name.split(":")[0] == model_id.split(":")[0]:
            value = entry.get("context_length")
            return int(value) if isinstance(value, int) and value > 0 else None
    return None


def _make_cloud_chat() -> Optional[Any]:
    """Cloud chat callable for RealTaskExecutor (HOS-066C, HOS-226).

    None when no cloud provider is configured — cloud is then entirely
    unreachable regardless of what AdaptiveRouter recommends, the safe
    default.

    HOS-226 : cette fabrique construisait un ``OpenRouterClient`` en dur.
    Elle passe maintenant par ``backend.ral.fournisseurs``, si bien
    qu'ajouter un fournisseur ne demande plus de l'éditer. C'est aussi
    l'endroit où le pare-feu de données du jalon suivant se posera : un
    seul passage par lequel quelque chose part chez un tiers.

    Le fournisseur est résolu **à chaque appel** et non capturé ici : une
    clé changée en configuration doit prendre effet sans redémarrage, et
    capturer l'objet ferait servir l'ancienne clé indéfiniment.
    """
    from backend.ral import fournisseurs as _cloud

    if not _cloud.fournisseurs():
        return None

    async def _cloud_chat(*, messages: list[dict[str, Any]], model: str,
                          num_ctx: Optional[int] = None,
                          racines: Optional[list[str]] = None) -> Any:
        # HOS-227 : le pare-feu, **avant** l'envoi. Après, ce serait un
        # constat de fuite. C'est le seul passage par lequel un prompt
        # part chez un tiers, et il est ici plutôt que dans l'exécuteur
        # pour que ce soit vrai de tout appelant, pas seulement de celui
        # qu'on a pensé à instrumenter.
        from backend.security import pare_feu

        decision = pare_feu.examiner(messages, racines=racines or [])
        _publier_la_decision(decision, model)
        if not decision.envoyable:
            raise _cloud.FournisseurIndisponible(
                f"pare-feu de données : {decision.raison}")

        # HOS-228 : le courtier choisit, au lieu de prendre le premier
        # enregistré. Il écarte celui qui vient de rendre un 429 —
        # « 429 → QUOTA → fournisseur B », et non « 429 → même
        # fournisseur → 429 ».
        from backend.ral.courtier import courtier

        broker = courtier()
        disponibles = _cloud.fournisseurs()
        choisi = broker.choisir(list(disponibles))
        if choisi is None:
            # Aucun distant utilisable. L'appelant se replie sur le
            # local, ce qu'il sait déjà faire — l'exception dit
            # « indisponible », pas « échec de la tâche ».
            etats = {n: v.etat.value for n, v in broker.etats().items()}
            raise _cloud.FournisseurIndisponible(
                f"aucun fournisseur distant utilisable : {etats}")

        provider = disponibles[choisi]
        try:
            reponse = await provider.chat(decision.messages, model=model,
                                          num_ctx=num_ctx)
        except Exception as exc:
            # La cause vient de la taxonomie (HOS-225), qui ne classe que
            # sur des indices nommés. Une cause non imputable au
            # fournisseur — un modèle qui rend une sortie inutilisable —
            # ne le met pas à l'écart.
            from backend.runs.taxonomie import classer

            classement = classer(str(exc))
            broker.signaler_echec(choisi, classement.cause)
            raise
        broker.signaler_succes(choisi)
        return reponse

    return _cloud_chat


def _publier_la_decision(decision: Any, model: str) -> None:
    """Tracer chaque décision du pare-feu (HOS-227).

    Toute décision, pas seulement les refus : savoir que trois cents
    prompts sont partis « autorisés » vaut autant que savoir que deux ont
    été refusés — c'est ce qui permet de dire si le pare-feu regarde
    vraiment quelque chose.

    L'aperçu des constats est déjà caviardé à la source : un événement de
    fuite qui citerait la valeur serait une seconde fuite (HOS-218).
    """
    from backend.security.pare_feu import Verdict

    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish("cloud.pare_feu", {
            "verdict": decision.verdict.value,
            "modele": model,
            "raison": decision.raison,
            "constats": [
                {"motif": c.motif, "sensibilite": c.sensibilite.value,
                 "fragment": c.fragment, "apercu": c.apercu}
                for c in decision.constats
            ],
        })
    except Exception:  # pragma: no cover - la trace ne casse pas l'envoi
        logger.warning("décision de pare-feu non publiée", exc_info=True)


def _make_execution_engine(c: Any) -> Any:
    from backend.agents.capability_matcher import CapabilityMatcher
    from backend.execution.mission_executor import MissionExecutor

    agent_registry = c.get("agent_supervisor").registry
    return MissionExecutor(
        task_executor=c.get("task_executor"),
        on_event=_dispatcher(c, "execution_engine"),
        # HOS-070: the real AgentRegistry (backend/agents/), the one
        # GET /api/v1/agents and the Cockpit's Agent Center actually read
        # from. Without this, every agent showed its initial "READY, 0
        # tasks" state forever, regardless of how many real missions ran —
        # nothing updated it outside of agent create/stop.
        agent_registry=agent_registry,
        # HOS-070: the real, multi-criteria selection engine (HOS-043),
        # wrapping the same registry — replaces AgentCoordinator's own
        # simpler keyword scoring instead of leaving two disconnected
        # selection engines, only one of which was ever actually reachable.
        capability_matcher=CapabilityMatcher(agent_registry),
        # HOS-070: real per-agent trust scoring — AgentTrustEngine.
        # record_result() existed and was never called by anything. Not the
        # full SecurityEngine.check_access() gate (see MissionExecutor's
        # own docstring for why: no default permissions/policies are
        # configured anywhere, so that gate would default-deny every real
        # mission today).
        trust_engine=c.get("security_engine").trust,
    )


# ── Mission layer ─────────────────────────────────────────────────────

def _empreinte_de_tache_octets() -> Optional[int]:
    """Ce qu'une tâche peut coûter au pire, en VRAM (R-3).

    ## Pourquoi le maximum, et pourquoi pas une prédiction

    Au moment où le graphe décide **combien** de nœuds lancer, personne ne
    sait encore quel modèle chacun prendra : c'est le RAL qui tranchera,
    plus tard, à l'intérieur de l'exécuteur. La seule borne honnête est
    donc le plus lourd des rôles configurés — 13,68 Gio ici, le rôle
    `reasoning`.

    Ces chiffres sont **relevés**, pas estimés : `config/models.yaml` porte
    un `vram_gb` par rôle, et c'est la même table que
    `_make_task_executor` donne déjà à l'admission sous le nom
    `_vram_gb_for`. Aucune seconde estimation n'est introduite ; §9 du
    cahier interdisait d'en inventer une, et il n'y en avait pas besoin.

    Conservateur par construction : une mission de tâches légères se verra
    accorder moins de places qu'elle n'aurait pu en tenir. On sous-répartit
    parfois ; on ne sur-répartit jamais.

    `None` quand aucun rôle ne déclare de `vram_gb` — le graphe retombe
    alors sur son repli documenté plutôt que sur un chiffre inventé.
    """
    from backend.core.config import load_models_config

    empreintes = [
        float(role["vram_gb"])
        for role in load_models_config().get("roles", {}).values()
        if isinstance(role, dict) and role.get("vram_gb")
    ]
    if not empreintes:
        return None
    return int(max(empreintes) * 1024 ** 3)


def _capacite_de_la_machine(c: Any) -> Optional[int]:
    """Combien de tâches la machine porte à cet instant.

    Une seule ligne de fond : la question est posée à `ResourceManager` et
    à personne d'autre. Le graphe ne lit ni la carte, ni `/api/ps`, ni un
    compteur — il lit cette réponse.

    `None` signifie « je ne sais pas » et laisse le graphe sur son repli ;
    `0` signifie « mesuré, plus de place », et le graphe le traduit en une
    seule tâche à la fois, l'admission de `RealTaskExecutor` restant seule
    à pouvoir refuser (A-15, §6.2).
    """
    gestionnaire = c.try_get("resource_manager")
    empreinte = _empreinte_de_tache_octets()
    if gestionnaire is None or empreinte is None:
        return None
    try:
        return int(gestionnaire.places_disponibles(empreinte))
    except Exception:
        logger.debug("capacité machine indisponible", exc_info=True)
        return None


def _slots_de_mission(mission: Any) -> Optional[int]:
    """Les slots du modèle imposé à cette mission, au plafond que la voix leur laisse (D21)."""
    modele = str(((getattr(mission, "metadata", None) or {}).get("routage") or {}).get("modele") or "")
    if not modele:
        return None
    from backend.core.config import load_models_config

    entree = (load_models_config().get("llamacpp") or {}).get(modele) or {}
    slots = int(entree.get("slots", 1))
    if slots <= 1:
        return None
    from backend.voice.omni import plafond_sous_agents

    return min(slots, plafond_sous_agents(slots))


def _make_graph_executor(c: Any) -> Any:
    """The DAG traverser, with its node hook bound to the real engine.

    ``execute_node`` has always been an injection point and nothing ever used
    it, so it fell back to ``lambda n: True`` — every node of every mission was
    declared successful without any work being done (R-002 P1).

    HOS-069: bound to ``execution_controller``, not ``execution_engine``
    directly, so a real node execution registers where ``/api/v1/execution``
    can see it — see node_execution.py's module docstring.
    """
    from backend.mission.graph_executor import GraphExecutor
    from backend.mission.node_execution import make_node_executor
    from backend.mission.routes import persist_mission

    return GraphExecutor(
        on_event=_dispatcher(c, "mission_executor"),
        execute_node=make_node_executor(c.get("execution_controller")),
        # HOS-252 : les transitions déterminantes d'une mission — démarrage,
        # nœud terminal, fin, annulation — deviennent durables. Le magasin
        # est celui de M-8 ; l'injection évite que la couche d'exécution
        # importe le routeur.
        persister=persist_mission,
        # R-3 : la concurrence suit la capacité réelle au lieu de
        # `mission_max_parallel_tasks`. Une fermeture, pas le gestionnaire
        # lui-même : le graphe ne doit pouvoir lui demander que ça.
        capacite_max=lambda: _capacite_de_la_machine(c),
        slots_de_mission=_slots_de_mission,
    )


def _bind_mission_routes(c: Any, svc: Any) -> list[Any]:
    from backend.mission.routes import create_mission_routes

    return [create_mission_routes(svc)]


def _benchmark_evidence_lookup(c: Any) -> Any:
    """Phase 4: the real ``(role_name, model_tag) -> QualificationVerdict``
    RuntimeRecommender can consult to soft-nudge its tier heuristic away
    from a Benchmark-Suite-DISQUALIFIED primary (see runtime_recommender.py
    — a role with no matching benchmark_suite.Role, or no run yet, resolves
    to NOT_MEASURED/UNKNOWN, which never changes anything)."""
    from backend.benchmark_suite.evidence import evidence_for
    from backend.benchmark_suite.qualification import QualificationGates, qualify

    from backend.benchmark_suite.qualif.attribution import verdict_routeur

    def _lookup(role_name: str, model_tag: str) -> Any:
        def legacy() -> Any:
            engine = c.get("benchmark_suite")
            store = engine._store  # noqa: SLF001 - same process, same store
            evidence = evidence_for(store, model=model_tag, role=role_name)
            return qualify(model_tag, role_name, evidence, QualificationGates())

        # La qualification par benchmarks publics fait foi quand elle a
        # tranché ; sinon le verdict S1-S8, étiqueté historique.
        return verdict_routeur(role_name, model_tag, legacy)

    return _lookup


def _make_mission_planner(c: Any) -> Any:
    from backend.connectors.inference_client import build_inference_client
    from backend.core.config import get_settings, load_models_config
    from backend.core.router import ModelRouter
    from backend.mission.planner.mission_planner import MissionPlanner
    from backend.mission.planner.runtime_recommender import RuntimeRecommender
    from backend.mission.planner.task_decomposer import TaskDecomposer

    # Built the same way get_agent_registry() and RealTaskExecutor._default_chat
    # build theirs (backend/core/agent_registry.py, backend/execution/
    # task_executor.py) — this planner talks to whatever endpoint the rest
    # of Hermes talks to, never a hardcoded one. Giving TaskDecomposer both
    # a client and a router is what turns on LLM-driven decomposition; every
    # other caller (including every existing test) constructs TaskDecomposer()
    # with neither, which keeps the original keyword-matching behaviour.
    settings = get_settings()
    models_config = load_models_config()
    ollama_client = build_inference_client(
        settings,
        timeout=120.0,
        keep_alive=getattr(settings, "ollama_keep_alive", "10m"),
        default_num_ctx=getattr(settings, "ollama_num_ctx", 8192),
    )
    from backend.connectors.openrouter_client import OpenRouterClient

    decomposer = TaskDecomposer(
        ollama_client=ollama_client,
        router=ModelRouter(models_config),
        models_config=models_config,
        cloud_client=OpenRouterClient.from_settings(),
    )

    return MissionPlanner(
        graph_executor=c.get("mission_executor"),
        on_event=_dispatcher(c, "mission_planner"),
        decomposer=decomposer,
        runtime_recommender=RuntimeRecommender(evidence_lookup=_benchmark_evidence_lookup(c)),
    )


def _bind_planner_routes(c: Any, svc: Any) -> list[Any]:
    from backend.mission.planner.routes import create_planner_routes
    from backend.mission.routes import (
        set_evolution_engine,
        set_memory_manager,
        set_mission_planner,
    )

    # The /missions router needs the planner to turn a described goal into a
    # DAG, but route binders run inline as each service is built and the planner
    # is built *after* the graph executor it depends on. Injecting from this side
    # keeps the ordering correct and avoids a mission_executor ↔ mission_planner
    # dependency cycle (R-002 P1).
    set_mission_planner(svc)
    # Same injection, same reason, for episodic write-back: /autonomous fed
    # episodic memory from mission one (AutonomousMemoryLoop), /missions
    # never did, even though both share one execution engine (R-002 P1).
    set_memory_manager(c.get("memory_manager"))
    # HOS-068: same reason again — mission completion now feeds
    # EvolutionEngine.ingest_metrics() (detection-only, see routes.py's
    # _feed_evolution_engine), mirroring what AutonomousMemoryLoop already
    # does for /autonomous goals.
    set_evolution_engine(c.get("evolution_engine"))
    return [create_planner_routes(svc)]


# ── Agent layer ───────────────────────────────────────────────────────

def _make_agent_supervisor(c: Any) -> Any:
    from backend.agents.agent_supervisor import AgentSupervisor

    return AgentSupervisor(on_event=_dispatcher(c, "agent_supervisor"))


def _bind_agent_routes(c: Any, svc: Any) -> list[Any]:
    from backend.agents.routes import create_agent_routes, set_trust_engine

    # HOS-070: real trust scores (fed by MissionExecutor — see
    # _make_execution_engine) surfaced through GET /api/v1/agents.
    set_trust_engine(c.get("security_engine").trust)
    return [create_agent_routes(svc)]


def _make_collaboration_engine(c: Any) -> Any:
    from backend.agents.collaboration.collaboration_engine import CollaborationEngine

    return CollaborationEngine(on_event=_dispatcher(c, "collaboration"))


def _bind_collaboration_routes(c: Any, svc: Any) -> list[Any]:
    from backend.agents.collaboration.routes import create_collaboration_routes

    return [create_collaboration_routes(svc)]


# ── Memory ────────────────────────────────────────────────────────────

def _make_memory_manager(c: Any) -> Any:
    from backend.memory.memory_manager import MemoryManager

    return MemoryManager(on_event=_dispatcher(c, "memory_manager"))


def _bind_memory_routes(c: Any, svc: Any) -> list[Any]:
    from backend.memory.routes import create_memory_routes

    return [create_memory_routes(svc)]


# ── Skills & tools (adopted module singletons) ────────────────────────

def _make_skill_distributor(c: Any) -> Any:
    """Adopt the distributor `backend.skills.routes` already assembled.

    That module builds the registry, profiler, cache, loader, selector and
    resolver at import time and wires them together correctly. Building a second
    set here would give the HTTP layer and the container two different skill
    registries — exactly the duplication this container exists to prevent.
    """
    from backend.skills import routes as skill_routes

    return skill_routes._distributor  # noqa: SLF001 - deliberate adoption


def _bind_skill_routes(c: Any, svc: Any) -> list[Any]:
    from backend.skills.routes import create_skill_routes

    return [create_skill_routes(svc)]


def _make_tool_platform(c: Any) -> Any:
    """Adopt the tool platform `backend.tools.routes` already assembled."""
    from backend.tools import routes as tool_routes

    return tool_routes._registry  # noqa: SLF001 - deliberate adoption


def _bind_tool_routes(c: Any, svc: Any) -> list[Any]:
    from backend.tools.routes import create_tool_routes, mcp_router

    # mcp_router carries its own /mcp prefix: the frontend calls /mcp/servers,
    # not /tools/mcp/servers.
    return [create_tool_routes(svc), mcp_router]


# ── Governance ────────────────────────────────────────────────────────
#
# `_make_policy_engine` et `_bind_policy_routes` ont ete retires en G-38
# (HOS-287) avec le module `backend/policy/` qu'ils construisaient. Le
# diagnostic de G-37 : ses trois responsabilites etaient portees ailleurs,
# il n'avait aucun appelant reel — `set_policy_engine` n'a jamais ete
# appele — et deux de ses dix regles CONTREDISAIENT la politique en
# vigueur. La gouvernance qui reste ici est `security_engine`, plus bas.


def _make_workspace_manager(c: Any) -> Any:
    import tempfile
    from pathlib import Path

    from backend.workspace.workspace_manager import WorkspaceManager

    # The default is a hardcoded POSIX /tmp path, which does not exist on
    # Windows; derive it from the platform temp dir instead.
    base = Path(tempfile.gettempdir()) / "hermes-workspaces"
    return WorkspaceManager(
        base_path=str(base),
        on_event=_dispatcher(c, "workspace_manager"),
    )


def _bind_workspace_routes(c: Any, svc: Any) -> list[Any]:
    from backend.workspace.routes import create_workspace_routes

    return [create_workspace_routes(svc)]


def _make_security_engine(c: Any) -> Any:
    from backend.security.security_engine import SecurityEngine

    return SecurityEngine(on_event=_dispatcher(c, "security_engine"))


def _bind_security_routes(c: Any, svc: Any) -> list[Any]:
    from backend.security.routes import create_security_routes

    return [create_security_routes(svc)]


# ── Execution ─────────────────────────────────────────────────────────

def _make_execution_controller(c: Any) -> Any:
    """Wrap the *shared* execution engine (HOS-069), not a private one.

    This used to "adopt" execution_routes' own module-level controller —
    built at import time around its own freshly-constructed
    ``MissionExecutor()``, completely disconnected from ``execution_engine``
    (the shared instance ``node_execution.py`` and
    ``AutonomousOrchestrator``'s DAG path drive directly). Every real task
    ever run through Missions or Autonomous executed on the shared engine;
    this controller's own ``_executions``/``_reports`` registries never saw
    any of it, so ``/execution/*`` and the Cockpit's Execution Center could
    never show real activity — "Aucune exécution enregistrée" was an
    accurate report of a structurally empty registry, not a display bug.
    """
    from backend.execution.execution_controller import ExecutionController

    return ExecutionController(c.get("execution_engine"))


def _bind_execution_routes(c: Any, svc: Any) -> list[Any]:
    from backend.execution.routes import create_execution_routes

    return [create_execution_routes(svc)]


# ── Evolution / conversation / explainability ──────────────

def _make_evolution_engine(c: Any) -> Any:
    """Le moteur détecte ; le journal d'évolution d'intelligence porte le
    cycle de vie (DETECTED → … → VERIFIED/ROLLED_BACK) et la porte Aegis a
    le dernier mot sur toute approbation — un validateur interne seul
    n'est pas une autorité de sécurité."""
    from backend.evolution.evolution_engine import EvolutionEngine
    from backend.evolution.intelligence_evolution import aegis_gate_reel
    from backend.model_intelligence import intelligence_routes

    ledger = intelligence_routes.get_evolution_ledger()
    ledger._on_event = _dispatcher(c, "intelligence_evolution")  # noqa: SLF001
    return EvolutionEngine(on_event=_dispatcher(c, "evolution_engine"),
                           aegis_gate=aegis_gate_reel(), ledger=ledger)


def _bind_evolution_routes(c: Any, svc: Any) -> list[Any]:
    from backend.evolution.routes import create_evolution_routes

    return [create_evolution_routes(svc)]


def _make_conversation_manager(c: Any) -> Any:
    from backend.conversation.conversation_manager import ConversationManager

    return ConversationManager()


def _bind_conversation_routes(c: Any, svc: Any) -> list[Any]:
    from backend.conversation.routes import create_conversation_routes

    return [create_conversation_routes(svc)]


def _make_explainer(c: Any) -> Any:
    from backend.explainability.decision_explainer import DecisionExplainer

    return DecisionExplainer()


def _bind_explainability_routes(c: Any, svc: Any) -> list[Any]:
    from backend.explainability.routes import create_explainability_routes

    return [create_explainability_routes(svc)]


# ── Model intelligence ────────────────────────────────────────────────

def _make_model_intelligence(c: Any) -> Any:
    """Adopt the AdaptiveRouter `model_intelligence.routes` already assembled.

    Its ``_get_router()`` wires the profiler, analyzer and predictor together;
    constructing a bare ``AdaptiveRouter()`` here would give the container a
    second router with its own disconnected profiler, so model scores recorded
    through HTTP would be invisible to the container's instance.
    """
    from backend.model_intelligence import routes as mi_routes

    return mi_routes._get_router()  # noqa: SLF001 - deliberate adoption


def _bind_model_intelligence_routes(c: Any, svc: Any) -> list[Any]:
    from backend.model_intelligence import routes as mi_routes

    # HOS-071: real ResourceManager so /models/recommend's own default (no
    # explicit max_vram_mb) and /models/optimize reason about VRAM that is
    # actually free/total right now, not a static guess — same
    # set_trust_engine()-style optional injection HOS-070 used for Agents.
    mi_routes.set_resource_manager(c.get("resource_manager"))
    from backend.model_intelligence.intelligence_routes import create_intelligence_routes

    return [mi_routes.create_model_intelligence_routes(svc),
            create_intelligence_routes(_dispatcher(c, "model_intelligence"))]


def _make_benchmark_suite(c: Any) -> Any:
    """Adopt the module-level BenchmarkEngine — one instance, same
    "adopt rather than construct a second one" reasoning as
    `_make_model_intelligence` above: the engine owns the single-run lock
    and the background event loop, and a second instance would have its
    own, disconnected copy of both."""
    from backend.benchmark_suite.engine import get_benchmark_engine

    return get_benchmark_engine()


def _bind_benchmark_suite_routes(c: Any, svc: Any) -> list[Any]:
    from backend.benchmark_suite import routes as bs_routes

    return [bs_routes.router]


def _make_banc(c: Any) -> Any:
    """Le banc de l'Arsenal. Singleton de module : il tient la file des mesures et le verrou « un seul processus la déroule »."""
    from backend.benchmark_suite.echelle.moteur import get_moteur_banc

    return get_moteur_banc()


def _bind_banc_routes(c: Any, svc: Any) -> list[Any]:
    from backend.benchmark_suite.echelle import routes as banc_routes

    return [banc_routes.router]


def _make_qualification(c: Any) -> Any:
    """Le moteur de campagnes de qualification — singleton de module, même
    raison que la batterie : il détient le verrou « une campagne à la
    fois » et sa boucle d'exécution."""
    from backend.benchmark_suite.qualif.campagne import get_moteur

    return get_moteur()


def _bind_qualification_routes(c: Any, svc: Any) -> list[Any]:
    from backend.benchmark_suite.qualif import routes as q_routes

    return [q_routes.router]


# ── Integrations ──────────────────────────────────────────────────────

def _make_ohmypi(c: Any) -> Any:
    """Adopt the adapter `oh_my_pi.routes` already built."""
    from backend.tools.connectors.oh_my_pi import routes as omp_routes

    return omp_routes._adapter  # noqa: SLF001 - deliberate adoption


def _bind_ohmypi_routes(c: Any, svc: Any) -> list[Any]:
    from backend.tools.connectors.oh_my_pi.routes import ohmypi_router

    return [ohmypi_router]


def _make_omarchy(c: Any) -> Any:
    """Build the native Omarchy service through the shared composition root."""
    from backend.core.bootstrap.omarchy_service import make_omarchy

    return make_omarchy(c)


def _make_code_intelligence(c: Any) -> Any:
    """Wire CodeIntelligenceAgent onto the same provider instance the
    ``ohmypi`` service and its HTTP routes already use (R-006).
    ``c.get("ohmypi")`` returns the exact adopted MCP adapter from
    ``_make_ohmypi`` above — building a fresh client here would give the CI
    agent a second, unbound view of the provider instead of the live one.
    """
    from backend.agents.specialized.code_intelligence.code_intelligence_agent import (
        create_code_intelligence_agent,
    )
    from backend.agents.specialized.code_intelligence.hermes_native_executor import (
        HermesNativeExecutor,
    )
    from backend.agents.specialized.ohmypi.ohmypi_agent import OhMyPiAgent
    from backend.connectors.inference_client import build_inference_client
    from backend.core.config import get_settings, load_models_config
    from backend.core.router import ModelRouter

    memory_manager = c.get("memory_manager")
    workspace_manager = c.get("workspace_manager")

    ohmypi_agent = OhMyPiAgent(
        on_event=_dispatcher(c, "ohmypi_agent"),
        mcp_adapter=c.get("ohmypi"),
        memory_manager=memory_manager,
        workspace_manager=workspace_manager,
    )
    ohmypi_agent.start()

    # Same construction as _make_mission_planner's TaskDecomposer: every real
    # inference path builds its own ModelRouter/OllamaClient pair from the
    # same settings/config rather than sharing a container-wide singleton,
    # since neither is stateful in a way that needs single-instance sharing.
    settings = get_settings()
    models_config = load_models_config()
    ollama_client = build_inference_client(
        settings,
        timeout=120.0,
        keep_alive=getattr(settings, "ollama_keep_alive", "10m"),
        default_num_ctx=getattr(settings, "ollama_num_ctx", 8192),
    )
    hermes_native_executor = HermesNativeExecutor(
        ollama_client=ollama_client,
        model_router=ModelRouter(models_config),
        on_event=_dispatcher(c, "hermes_native_executor"),
    )

    return create_code_intelligence_agent(
        on_event=_dispatcher(c, "code_intelligence"),
        ohmypi_agent=ohmypi_agent,
        hermes_native_executor=hermes_native_executor,
        memory_manager=memory_manager,
    )


# ── Monitoring ────────────────────────────────────────────────────────

def _make_system_monitor(c: Any) -> Any:
    from backend.monitoring.system_monitor import SystemMonitor

    return SystemMonitor()


# ======================================================================
# The catalogue
# ======================================================================

SERVICE_SPECS: tuple[ServiceSpec, ...] = (
    # ── Core event plumbing (built first: everything else emits through it) ──
    ServiceSpec(
        key="event_hub",
        name="Event Hub",
        category=ComponentCategory.CORE,
        factory=_make_event_hub,
        description="WebSocket fan-out to connected Cockpit clients",
        capabilities=("event_fanout", "websocket"),
    ),
    ServiceSpec(
        key="system_event_bus",
        name="System Event Bus",
        category=ComponentCategory.CORE,
        factory=_make_system_event_bus,
        description="Durable, queryable pub/sub bus (HOS-025)",
        capabilities=("pubsub", "event_history"),
    ),
    ServiceSpec(
        key="event_dispatcher",
        name="Event Dispatcher",
        category=ComponentCategory.CORE,
        factory=_make_dispatcher,
        dependencies=("event_hub", "system_event_bus"),
        description="The single on_event seam handed to every subsystem",
        capabilities=("event_dispatch",),
    ),
    # ── Runtime ──
    ServiceSpec(
        key="resource_manager",
        name="Resource Manager",
        category=ComponentCategory.RUNTIME,
        factory=_make_resource_manager,
        dependencies=("event_dispatcher",),
        route_binder=_bind_resource_routes,
        produced_events=("resource.allocated", "resource.released", "resource.threshold"),
        description="VRAM/RAM allocation and thresholds (HOS-035)",
        capabilities=("vram_allocation", "ram_allocation"),
    ),
    ServiceSpec(
        key="runtime_orchestrator",
        name="Runtime Orchestrator",
        category=ComponentCategory.RUNTIME,
        factory=_make_runtime_orchestrator,
        dependencies=("event_dispatcher",),
        # Routes `/runtime/orchestrator/*` retirées le 2026-10-29 (décision de l'opérateur) : aucun appelant, aucune
        # décision enregistrée. La classe reste : `DecisionEngine` lui demande le runtime réellement utilisé.
        produced_events=("orchestrator.decision",),
        description="Runtime selection and arbitration (HOS-038)",
        capabilities=("runtime_selection",),
    ),
    ServiceSpec(
        key="recovery_engine",
        name="Runtime Recovery Engine",
        category=ComponentCategory.RUNTIME,
        factory=_make_recovery_engine,
        dependencies=("event_dispatcher",),
        route_binder=_bind_recovery_routes,
        produced_events=("recovery.started", "recovery.completed"),
        description="Failure recovery policies and actions (HOS-036)",
        capabilities=("recovery", "circuit_breaker"),
    ),
    ServiceSpec(
        key="runtime_intelligence",
        name="Runtime Intelligence",
        category=ComponentCategory.RUNTIME,
        factory=_make_learning_engine,
        dependencies=("event_dispatcher",),
        route_binder=_bind_intelligence_routes,
        description="Scoring, learning and recommendations (HOS-037)",
        capabilities=("scoring", "recommendation"),
    ),
    ServiceSpec(
        key="runtime_event_bus",
        name="Runtime Event Bus",
        category=ComponentCategory.RUNTIME,
        factory=_make_runtime_event_bus,
        route_binder=_bind_runtime_event_routes,
        produced_events=(
            "runtime.started",
            "runtime.failed",
            "runtime.health_changed",
            "routing.decision",
        ),
        consumed_events=("runtime.stopped", "runtime.recovered"),
        description="Runtime-scoped event stream + WebSocket (HOS-034)",
        capabilities=("runtime_events", "websocket"),
    ),
    ServiceSpec(
        key="task_executor",
        name="Real Task Executor",
        category=ComponentCategory.EXECUTION,
        factory=_make_task_executor,
        # model_intelligence isn't consulted through the container (the
        # factory reaches its module-level singleton directly, like
        # _make_model_intelligence itself does) — declared here so the
        # dependency graph reflects the real coupling introduced by
        # model_for/on_execution rather than hiding it. resource_manager is
        # a real dependency (HOS-069): real VRAM admission checking before
        # each local inference call.
        dependencies=("event_dispatcher", "model_intelligence", "resource_manager",
                      "runtime_intelligence"),
        produced_events=("execution.task_completed",),
        description="Performs the actual work for one task (R-001)",
        capabilities=("inference", "task_execution"),
    ),
    ServiceSpec(
        key="execution_engine",
        name="Task Execution Pipeline",
        category=ComponentCategory.EXECUTION,
        factory=_make_execution_engine,
        # agent_supervisor is a real dependency since HOS-070: its registry
        # is what a real task execution now syncs status/metrics into.
        # security_engine likewise: its AgentTrustEngine now gets fed real
        # outcomes.
        dependencies=("task_executor", "event_dispatcher", "agent_supervisor",
                      "security_engine"),
        produced_events=(
            "execution.started", "execution.planning", "execution.task_started",
            "execution.task_completed", "execution.completed", "execution.failed",
        ),
        description="Scheduler, coordinator, validation and feedback pipeline "
                    "shared by /missions and /autonomous (HOS-050)",
        capabilities=("task_pipeline", "validation", "scheduling"),
    ),
    # ── Mission ──
    ServiceSpec(
        key="mission_executor",
        name="Mission Graph Executor",
        category=ComponentCategory.MISSION,
        factory=_make_graph_executor,
        # execution_controller is what its execute_node hook delegates to
        # (HOS-069 — it wraps the same shared execution_engine, but routing
        # through it is what makes a real node execution visible to
        # /api/v1/execution); without it the DAG would fall back to
        # declaring every node successful.
        dependencies=("event_dispatcher", "execution_controller"),
        route_binder=_bind_mission_routes,
        produced_events=("mission.started", "mission.completed", "mission.failed"),
        description="Mission DAG execution (HOS-041)",
        capabilities=("mission_graph", "dag_execution"),
    ),
    ServiceSpec(
        key="mission_planner",
        name="Intelligent Mission Planner",
        category=ComponentCategory.MISSION,
        factory=_make_mission_planner,
        # memory_manager and evolution_engine aren't planning dependencies —
        # they ride along here because _bind_planner_routes is the injection
        # point that already reaches into backend.mission.routes' module
        # state after both mission_executor and this service exist (see its
        # docstring). HOS-068 adds evolution_engine for the same reason
        # memory_manager is already here: mission completion now feeds
        # EvolutionEngine.ingest_metrics(), mirroring the autonomous memory
        # loop's write-back.
        dependencies=("mission_executor", "event_dispatcher", "memory_manager", "evolution_engine"),
        route_binder=_bind_planner_routes,
        produced_events=("mission.created",),
        description="Mission decomposition and planning (HOS-042)",
        capabilities=("planning", "decomposition"),
    ),
    # ── Agents ──
    ServiceSpec(
        key="agent_supervisor",
        name="Agent Supervisor",
        category=ComponentCategory.AGENT,
        factory=_make_agent_supervisor,
        # security_engine is a real dependency of the *route binder*
        # (HOS-070: injects the real AgentTrustEngine into agents/routes.py),
        # not of the factory itself — declared here so build order puts it
        # first regardless.
        dependencies=("event_dispatcher", "security_engine"),
        route_binder=_bind_agent_routes,
        produced_events=("agent.registered", "agent.state_changed", "agent.failed"),
        description="Agent lifecycle and dispatch (HOS-043)",
        capabilities=("agent_lifecycle", "dispatch"),
    ),
    ServiceSpec(
        key="collaboration",
        name="Multi-Agent Collaboration",
        category=ComponentCategory.AGENT,
        factory=_make_collaboration_engine,
        dependencies=("event_dispatcher",),
        route_binder=_bind_collaboration_routes,
        produced_events=("delegation.requested", "consensus.reached", "conflict.resolved"),
        description="Delegation, consensus, conflict resolution (HOS-044)",
        capabilities=("delegation", "consensus", "review"),
    ),
    # ── Memory ──
    ServiceSpec(
        key="memory_manager",
        name="Unified Memory",
        category=ComponentCategory.MEMORY,
        factory=_make_memory_manager,
        dependencies=("event_dispatcher",),
        route_binder=_bind_memory_routes,
        produced_events=("memory.stored", "memory.indexed", "experience.recorded"),
        description="Working/episodic/semantic/procedural memory (HOS-047)",
        capabilities=("hybrid_search", "knowledge_graph", "embeddings"),
    ),
    # ── Skills & tools ──
    ServiceSpec(
        key="skill_distributor",
        name="Dynamic Skills",
        category=ComponentCategory.SKILL,
        factory=_make_skill_distributor,
        route_binder=_bind_skill_routes,
        produced_events=("skill.loaded", "skill.selected", "skill.distributed"),
        description="Skill selection, loading and distribution (HOS-048)",
        adopts_module_singleton=True,
        capabilities=("skill_selection", "skill_distribution"),
    ),
    ServiceSpec(
        key="tool_platform",
        name="MCP & Tool Platform",
        category=ComponentCategory.TOOL,
        factory=_make_tool_platform,
        route_binder=_bind_tool_routes,
        produced_events=("tool.executed", "mcp.connected"),
        description="Tool registry, execution, MCP clients (HOS-049)",
        adopts_module_singleton=True,
        capabilities=("tool_execution", "mcp_client", "sandbox"),
    ),
    # ── Governance ──
    # Le `ServiceSpec` `policy_engine` (HOS-046) a ete retire en G-38.
    # Ses trois `produced_events` — `approval.requested`,
    # `approval.granted`, `audit.created` — comptaient ZERO occurrence sur
    # le bus durable : rien n'appelait `PolicyEngine.evaluate`, seul
    # emetteur des trois. Les responsabilites qu'il declarait sont portees
    # par `security_engine` (Aegis, ci-dessous) pour la politique et les
    # approbations, et par `backend/core/audit_log.py` pour le journal.
    ServiceSpec(
        key="workspace_manager",
        name="Workspace & Sandbox",
        category=ComponentCategory.WORKSPACE,
        factory=_make_workspace_manager,
        dependencies=("event_dispatcher",),
        route_binder=_bind_workspace_routes,
        produced_events=("workspace.created", "workspace.locked", "artifact.created"),
        description="Isolated agent workspaces (HOS-045)",
        capabilities=("workspace", "isolation", "artifacts"),
    ),
    ServiceSpec(
        key="security_engine",
        name="Security & Trust",
        category=ComponentCategory.POLICY,
        factory=_make_security_engine,
        dependencies=("event_dispatcher",),
        route_binder=_bind_security_routes,
        produced_events=(
            "security.permission.denied",
            "security.threat.detected",
            "security.agent.trust.updated",
        ),
        description="Permissions, trust, threats, isolation (HOS-057)",
        capabilities=("permissions", "trust", "threat_detection"),
    ),
    # ── Execution ──
    ServiceSpec(
        key="execution_controller",
        name="Autonomous Mission Execution",
        category=ComponentCategory.EXECUTION,
        factory=_make_execution_controller,
        # HOS-069: wraps the shared execution_engine rather than a private
        # instance — see _make_execution_controller's docstring.
        dependencies=("execution_engine",),
        route_binder=_bind_execution_routes,
        produced_events=("execution.started", "execution.completed", "checkpoint.saved"),
        description="Execution state machine and controller (HOS-050)",
        capabilities=("execution", "checkpointing"),
    ),
    # ── Evolution, conversation, explainability ──
    ServiceSpec(
        key="evolution_engine",
        name="Self Evolution Engine",
        category=ComponentCategory.SYSTEM,
        factory=_make_evolution_engine,
        dependencies=("event_dispatcher",),
        route_binder=_bind_evolution_routes,
        produced_events=("proposal.created", "proposal.applied", "evolution.completed"),
        description="Improvement detection, simulation, application (HOS-058)",
        capabilities=("self_improvement", "proposal_simulation"),
    ),
    ServiceSpec(
        key="conversation_manager",
        name="Conversation Intelligence",
        category=ComponentCategory.SYSTEM,
        factory=_make_conversation_manager,
        route_binder=_bind_conversation_routes,
        # G-45, clos le 2026-10-02 : on déclarait `conversation.started` et
        # `conversation.message`, que rien n'a jamais publiés et que la
        # liste blanche de l'EventHub aurait jetés. Ce que les routes de
        # conversation publient réellement, c'est `chat.token`
        # (`CHAT_EVENTS`) ; la déclaration dit désormais ça, et
        # `test_declaration_conversation_g45` la tient alignée.
        produced_events=("chat.token",),
        description="Sessions, intent routing, contextual responses (HOS-064)",
        capabilities=("conversation", "intent_analysis"),
    ),
    ServiceSpec(
        key="explainability",
        name="Explainability",
        category=ComponentCategory.SYSTEM,
        factory=_make_explainer,
        route_binder=_bind_explainability_routes,
        produced_events=("decision.explained",),
        description="Human-readable decision explanations (HOS-064)",
        capabilities=("explanation",),
    ),
    ServiceSpec(
        key="model_intelligence",
        name="Model Intelligence",
        category=ComponentCategory.SYSTEM,
        factory=_make_model_intelligence,
        route_binder=_bind_model_intelligence_routes,
        # resource_manager is a route-binder-only dependency (HOS-071,
        # same pattern as agent_supervisor's security_engine dependency in
        # HOS-070): the factory itself doesn't need it, but
        # _bind_model_intelligence_routes does, and the dependency graph
        # should reflect that real coupling rather than hide it. Same for
        # event_dispatcher: the /intelligence routes publish through it.
        dependencies=("resource_manager", "event_dispatcher"),
        produced_events=("model.profiled", "model.recommended",
                         "intelligence.outcome_recorded", "intelligence.drift_detected"),
        description="Model profiling, prediction, adaptive routing (HOS-065)",
        adopts_module_singleton=True,
        capabilities=("model_profiling", "adaptive_routing"),
    ),
    ServiceSpec(
        key="benchmark_suite",
        name="Hermes Benchmark Suite",
        category=ComponentCategory.SYSTEM,
        factory=_make_benchmark_suite,
        route_binder=_bind_benchmark_suite_routes,
        produced_events=(
            "benchmark.started", "benchmark.task_completed",
            "benchmark.completed", "benchmark.cancelled", "benchmark.failed",
        ),
        description="Real-execution benchmark suite for local models (Models → Benchmark)",
        adopts_module_singleton=True,
        capabilities=("model_benchmarking",),
    ),
    ServiceSpec(
        key="banc",
        name="Banc de l'Arsenal",
        category=ComponentCategory.SYSTEM,
        factory=_make_banc,
        route_binder=_bind_banc_routes,
        dependencies=("qualification",),
        produced_events=("banc.mesure.started", "banc.epreuve", "banc.mesure.completed"),
        description="Notes par niveau, duels entre deux modèles et file de nuit (Arsenal › Bancs d'essai)",
        adopts_module_singleton=True,
        capabilities=("model_benchmarking",),
    ),
    ServiceSpec(
        key="qualification",
        name="Qualification des modèles",
        category=ComponentCategory.SYSTEM,
        factory=_make_qualification,
        route_binder=_bind_qualification_routes,
        dependencies=("benchmark_suite",),
        produced_events=(
            "qualification.campagne.started", "qualification.execution.started",
            "qualification.item", "qualification.execution.completed",
            "qualification.campagne.completed", "qualification.preparation",
        ),
        description="Campagnes de benchmarks publics versionnés et attribution des rôles par portes explicites",
        adopts_module_singleton=True,
        capabilities=("model_qualification",),
    ),
    # ── Integrations ──
    ServiceSpec(
        key="ohmypi",
        name="Oh My Pi Integration",
        category=ComponentCategory.INTEGRATION,
        factory=_make_ohmypi,
        route_binder=_bind_ohmypi_routes,
        produced_events=("ohmypi.executed",),
        description="Oh My Pi capabilities bridge (HOS-055C)",
        adopts_module_singleton=True,
        capabilities=("shell", "automation"),
    ),
    ServiceSpec(
        key="omarchy",
        name="Omarchy Integration",
        category=ComponentCategory.INTEGRATION,
        factory=_make_omarchy,
        dependencies=("event_dispatcher",),
        produced_events=("omarchy.command.executed", "omarchy.theme.changed"),
        description="Native Omarchy Linux integration with Aegis-gated CLI operations",
        capabilities=("omarchy", "theme_control", "linux_desktop"),
    ),
    ServiceSpec(
        key="code_intelligence",
        name="Code Intelligence Agent",
        category=ComponentCategory.AGENT,
        factory=_make_code_intelligence,
        dependencies=("ohmypi", "memory_manager", "workspace_manager", "event_dispatcher"),
        produced_events=(
            "ci.agent.ready", "ci.routing.decided", "ci.task.started",
            "ci.task.completed", "ci.task.failed",
            "ci.memory.recorded",
        ),
        description="Routes code tasks to Oh My Pi/Hermes-native (HOS-055D, R-006)",
        capabilities=("code_routing", "code_analysis", "code_execution"),
    ),
    # ── Monitoring ──
    ServiceSpec(
        key="system_monitor",
        name="System Monitor",
        category=ComponentCategory.SYSTEM,
        factory=_make_system_monitor,
        produced_events=("system.metrics",),
        description="CPU/RAM/disk sampling and history (HOS-062)",
        capabilities=("metrics", "monitoring"),
    ),
)


SPECS_BY_KEY: dict[str, ServiceSpec] = {s.key: s for s in SERVICE_SPECS}


def resolve_build_order() -> list[ServiceSpec]:
    """Topologically order the specs so dependencies are built first.

    Raises ``ValueError`` on an unknown dependency or a cycle — both are
    assembly bugs that must fail loudly at startup rather than produce a
    half-built container.
    """
    ordered: list[ServiceSpec] = []
    state: dict[str, int] = {}  # 0 = visiting, 1 = done

    def visit(key: str, trail: tuple[str, ...]) -> None:
        if state.get(key) == 1:
            return
        if state.get(key) == 0:
            cycle = " -> ".join(trail + (key,))
            raise ValueError(f"dependency cycle among services: {cycle}")
        spec = SPECS_BY_KEY.get(key)
        if spec is None:
            raise ValueError(
                f"service {trail[-1] if trail else '?'!r} depends on unknown service {key!r}"
            )
        state[key] = 0
        for dep in spec.dependencies:
            visit(dep, trail + (key,))
        state[key] = 1
        ordered.append(spec)

    for spec in SERVICE_SPECS:
        visit(spec.key, ())
    return ordered
