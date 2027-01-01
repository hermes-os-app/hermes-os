"""REST API routes for Hermes OS Model Intelligence (HOS-065)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel

logger = logging.getLogger("hermes_os.model_intelligence.routes")

from .adaptive_router import AdaptiveRouter, CloudGate
from .cloud_catalog import CloudModelCatalog
from .model_evolution_adapter import ModelEvolutionAdapter
from .model_intelligence_models import RuntimeBackend, TaskContext, TaskType
from .model_memory_adapter import ModelMemoryAdapter
from .model_profiler import ModelProfiler
from .profils_mesures import appliquer_depuis_le_magasin
from .model_predictor import ModelPredictor
from .model_runtime_optimizer import ModelRuntimeOptimizer
from .performance_analyzer import PerformanceAnalyzer

_profiler: ModelProfiler | None = None
_analyzer: PerformanceAnalyzer | None = None
_predictor: ModelPredictor | None = None
_router: AdaptiveRouter | None = None
_optimizer: ModelRuntimeOptimizer | None = None
_memory: ModelMemoryAdapter | None = None
_evolution: ModelEvolutionAdapter | None = None
_cloud_catalog: CloudModelCatalog | None = None
_cloud_catalog_checked = False
_resource_manager: Any = None
_decision_service: Any = None
_policy_store: Any = None


def set_resource_manager(resource_manager: Any) -> None:
    """Inject the real ResourceManager (HOS-071) so recommendations reason
    about VRAM that is actually free right now, not a static guess. None
    (the default, e.g. in hermetic tests) falls back to the old fixed
    8192MB ceiling everywhere that reads it — unchanged prior behaviour."""
    global _resource_manager
    _resource_manager = resource_manager


def _real_vram_mb(*, total: bool = False) -> int | None:
    """Real, current VRAM from the GPU monitor — free by default (what a
    recommendation should actually be constrained by), or total when asked
    (what a runtime/quantization comparison should be sized against). None
    if no resource manager is wired or the GPU can't be read, so callers
    can fall back to their own static default rather than pretending 0GB
    is available."""
    if _resource_manager is None:
        return None
    try:
        gpu = _resource_manager.get_gpu_info()
        # A-15 : même raison qu'en `service_registry._max_vram_mb_now` —
        # un zéro de prudence n'est pas une mesure et ne doit pas
        # contraindre une recommandation.
        if (not gpu.available or gpu.vram_total_bytes <= 0
                or not getattr(gpu, "occupation_mesuree", True)):
            return None
        bytes_value = gpu.vram_total_bytes if total else gpu.vram_free_bytes
        return max(0, int(bytes_value / (1024 * 1024)))
    except Exception:
        return None


def _get_profiler() -> ModelProfiler:
    global _profiler
    if _profiler is None:
        # HOS-071 Phase B: wires the analyzer so ranking uses the one real
        # compute_model_score() formula instead of ModelProfile's own,
        # separately-maintained overall_score property.
        _profiler = ModelProfiler(analyzer=_get_analyzer())
        # G-13. Meme raisonnement que appliquer_depuis_le_magasin juste en
        # dessous : rejoue l'historique de performance persiste (db/) sur
        # l'instance partagee reelle seulement, pour que tokens_per_second
        # et historical_success_rate survivent a un redemarrage au lieu de
        # repartir a zero a chaque fois qu'un profil est recree depuis
        # PREDEFINED_MODELS.
        _profiler.charger_historique_persiste()
        # HOS-144. Sans ceci, chaque profil rend le meme `task_scores.get(
        # type, 0.5)` et le routeur departage sur le critere suivant : la
        # taille. C'est ainsi que toutes les missions tournaient sur le plus
        # petit modele, y compris pour ecrire des tests.
        #
        # Verse apres la construction et non dans `ModelProfiler.__init__` :
        # quatre autres modules construisent leur propre profileur, et un
        # acces SQLite dans le constructeur les ferait tous ouvrir la base
        # au demarrage pour un service qu'ils n'utilisent pas.
        bilan = appliquer_depuis_le_magasin(_profiler)
        if bilan["scores"]:
            logger.info(
                "profils du routeur : %d score(s) verses depuis %d profil(s) mesure(s)",
                bilan["scores"], bilan["profils"],
            )
    return _profiler


def _get_policy_store() -> Any:
    """Les versions de politique de score, persistées. Le fournisseur de
    politique active du processus (`scoring_policy.installer_fournisseur`)
    y est branché ici, une fois : c'est ce qui fait qu'une politique
    approuvée change réellement le routage."""
    global _policy_store
    if _policy_store is None:
        from .intelligence_store import get_store
        from .scoring_policy import ScoringPolicyStore, installer_fournisseur

        _policy_store = ScoringPolicyStore(get_store())
        installer_fournisseur(_policy_store.active)
    return _policy_store


def _get_analyzer() -> PerformanceAnalyzer:
    global _analyzer
    if _analyzer is None:
        _analyzer = PerformanceAnalyzer(policy_provider=_get_policy_store().active)
    return _analyzer


def _get_decision_service() -> Any:
    """Le service de décision du processus : journal, résultats, apprentissage."""
    global _decision_service
    if _decision_service is None:
        from .decision_service import DecisionService
        from .intelligence_store import get_store

        # Le routeur est résolu à chaque décision (`lambda`), jamais figé :
        # celui que le conteneur adopte — ou qu'un test substitue — décide.
        _decision_service = DecisionService(lambda: _get_router(), get_store(),
                                            profiler=_get_profiler())
    return _decision_service


def set_decision_event_sink(on_event: Any) -> None:
    """Brancher les événements d'intelligence sur le bus du conteneur."""
    _get_decision_service()._on_event = on_event  # noqa: SLF001


def _get_predictor() -> ModelPredictor:
    global _predictor
    if _predictor is None:
        # HOS-071 Phase B: same analyzer instance as _get_profiler(), so
        # rank_models() (the real recommendation) and the ranking table
        # agree on what "best" means.
        _predictor = ModelPredictor(analyzer=_get_analyzer())
    return _predictor


def _get_cloud_catalog() -> CloudModelCatalog | None:
    """None when OPENROUTER_API_KEY isn't configured — the safe default:
    cloud escalation (HOS-066C) stays off and recommend() behaves exactly as
    it did before this feature existed. Checked once per process: an empty
    key is a deployment choice, not something that becomes true mid-run."""
    global _cloud_catalog, _cloud_catalog_checked
    if not _cloud_catalog_checked:
        _cloud_catalog_checked = True
        from backend.core.config import get_settings

        settings = get_settings()
        if settings.openrouter_api_key:
            _cloud_catalog = CloudModelCatalog(
                settings.openrouter_api_key,
                _get_profiler(),
                reserve_daily_requests=settings.openrouter_daily_reserve,
            )
    return _cloud_catalog


def _cloud_authorized() -> bool:
    """Aegis's cloud_inference category, evaluated fresh each time (cheap:
    load_security_config() is lru_cache'd, and AegisEngine.evaluate() is a
    pure, local rules check — no network, no model call). At the shipped
    autonomy_level "low" this always returns False (human validation
    required), which is what keeps cloud escalation off automatically out
    of the box even with a real API key configured."""
    from backend.core.config import get_settings, load_security_config
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    settings = get_settings()
    matrix = PermissionMatrix(load_security_config())
    engine = AegisEngine(matrix, settings.allowed_paths_list)
    decision = engine.evaluate(ActionRequest(
        action_type="cloud_inference",
        description="OpenRouter free-model escalation",
        requesting_agent="model_intelligence",
    ))
    return decision.verdict == Verdict.ALLOW


def _get_router() -> AdaptiveRouter:
    global _router
    if _router is None:
        _router = AdaptiveRouter(
            profiler=_get_profiler(),
            analyzer=_get_analyzer(),
            predictor=_get_predictor(),
            # HOS-071 Phase D: real combined model+runtime+quantization
            # search instead of two independent heuristics — see
            # set_runtime_optimizer()'s docstring.
            runtime_optimizer=_get_optimizer(),
        )
        catalog = _get_cloud_catalog()
        if catalog is not None:
            _router.set_cloud(CloudGate(
                authorized=_cloud_authorized,
                has_quota=catalog.has_budget,
                refresh_catalog=catalog.refresh,
            ))
        # Phase 4: wired lazily (imported here, not at module scope) so
        # model_intelligence never depends on benchmark_suite at import
        # time — only when a real recommend() call actually asks for a
        # qualification-gated role. A missing/broken Benchmark Suite store
        # must not prevent the router itself from constructing.
        _router.set_evidence_gate(_benchmark_evidence_gate)
        _brancher_mesures(_router)
    return _router


def _brancher_mesures(router: AdaptiveRouter) -> None:
    """Les agrégats mesurés par configuration, lus par le routeur pour ses
    estimations et la dimension énergie de Pareto."""
    from . import config_measures
    from .intelligence_store import get_store

    router.set_measured_config(lambda model: config_measures.best_measured(get_store(), model))


def _benchmark_evidence_gate(role_name: str, model_tag: str) -> Any:
    from backend.benchmark_suite.engine import get_benchmark_engine
    from backend.benchmark_suite.evidence import evidence_for
    from backend.benchmark_suite.qualification import QualificationGates, qualify

    from backend.benchmark_suite.qualif.attribution import verdict_routeur

    def legacy() -> Any:
        store = get_benchmark_engine()._store  # noqa: SLF001 - same process, same store
        evidence = evidence_for(store, model=model_tag, role=role_name)
        return qualify(model_tag, role_name, evidence, QualificationGates())

    return verdict_routeur(role_name, model_tag, legacy)


def get_cloud_fallback_model(task_type: str = "") -> str | None:
    """A cloud (OpenRouter free-model) id to retry against when a *local*
    attempt has already failed for this task_type (HOS-066C) — used by
    BaseAgent/TaskDecomposer's resilience fallback, so it goes through the
    exact same authorization/quota/catalogue gate as the task-execution
    pipeline rather than a second, looser check.

    ``cloud_escalation_allowed=True`` forces the gate open regardless of
    whether local profiles look "viable" on paper — appropriate here
    specifically because local has *already* failed for a reason
    AdaptiveRouter's VRAM-only viability check cannot see (Ollama
    unreachable), not because the task is inherently cloud-worthy.

    None means "no real cloud option right now" (not configured, not
    authorized, no quota, or nothing registered) — callers must treat that
    as "give up on this attempt", never invent a model id.
    """
    router = _get_router()
    tt = TaskType(task_type) if task_type in TaskType._value2member_map_ else TaskType.GENERAL
    decision = router.recommend(TaskContext(task_type=tt, cloud_escalation_allowed=True))
    if decision.runtime == RuntimeBackend.OPENROUTER:
        return decision.model_id
    return None


def _get_optimizer() -> ModelRuntimeOptimizer:
    global _optimizer
    if _optimizer is None:
        _optimizer = ModelRuntimeOptimizer()
    return _optimizer


def _get_memory() -> ModelMemoryAdapter:
    global _memory
    if _memory is None:
        _memory = ModelMemoryAdapter()
    return _memory


def _get_evolution_adapter() -> ModelEvolutionAdapter:
    global _evolution
    if _evolution is None:
        _evolution = ModelEvolutionAdapter(
            profiler=_get_profiler(), analyzer=_get_analyzer(),
        )
    return _evolution


def _sync_profiler_from_ollama(profiler: ModelProfiler) -> None:
    """Best-effort real-time catalogue refresh (HOS-073, then llama.cpp-
    primary pass) — see ModelProfiler.sync_catalog()'s own docstring.
    Called from the Cockpit's two real listing entry points so a model the
    user just pulled/downloaded shows up without a backend restart."""
    from backend.core.config import get_settings

    try:
        profiler.sync_catalog(get_settings().ollama_api_url)
    except Exception:
        pass


def handle_get_intelligence() -> dict[str, Any]:
    """GET /models/intelligence"""
    profiler = _get_profiler()
    _sync_profiler_from_ollama(profiler)
    return {
        "success": True,
        "data": profiler.get_stats(),
    }


def handle_get_ranking(task_type: str = "", limit: int = 100) -> dict[str, Any]:
    """GET /models/ranking

    ``limit`` default raised from 5 to 100 (HOS-073) — the Cockpit's own
    ranking table and benchmark model-select called this with no explicit
    limit at all, so only the top 5 of every registered model ever
    appeared, silently hiding the rest regardless of how many were really
    available.
    """
    profiler = _get_profiler()
    _sync_profiler_from_ollama(profiler)
    tt = TaskType(task_type) if task_type and task_type in TaskType._value2member_map_ else None
    top = profiler.get_top_models(tt, limit)
    return {
        "success": True,
        "policy_version": _get_analyzer().policy.version,
        "models": [
            {
                "model_id": m.model_id,
                "name": m.name,
                "score": round(profiler._score(m), 3),  # noqa: SLF001
                "score_breakdown": profiler.score_breakdown(m),
                "parameters_b": m.parameters_b,
                "vram_mb": m.vram_required_mb,
                "tps": round(m.tokens_per_second, 1),
                "success_rate": round(m.success_rate, 3),
                "tags": m.tags,
            }
            for m in top
        ],
    }


def handle_recommend(task_description: str, language: str = "python",
                     max_vram_mb: int | None = None,
                     task_type: str = "") -> dict[str, Any]:
    """POST /models/recommend

    ``max_vram_mb=None`` (the caller didn't specify one) now resolves to
    the real, currently-free VRAM (HOS-071 Phase A) instead of a static
    8192MB guess — falls back to that same 8192 default only when no
    resource manager is wired. An explicit caller-supplied value is always
    honoured as-is, same as before.

    A real measurement of 0MB free (GPU fully occupied) must stay 0, not be
    coerced to the 8192 guess by ``or`` truthiness — that would tell the
    router 8GB is free when nothing is, and it would happily recommend a
    model that has nowhere to fit. Only ``None`` (no measurement available)
    falls back to the static default.
    """
    router = _get_router()
    measured_vram = _real_vram_mb()
    resolved_vram = (
        max_vram_mb if max_vram_mb is not None
        else (measured_vram if measured_vram is not None else 8192)
    )
    decision = _get_decision_service().advisory(
        task_description, max_vram_mb=resolved_vram, language=language,
        task_type_hint=task_type or None)
    return {
        "success": True,
        "decision": {
            "model_id": decision.model_id,
            "model_name": decision.model_name,
            "runtime": decision.runtime.value,
            "quantization": decision.quantization.value,
            "confidence": round(decision.confidence, 3),
            "reason": decision.reason,
            "estimated_latency_ms": decision.estimated_latency_ms,
            "estimated_tps": decision.estimated_tokens_per_second,
            "estimated_vram_mb": decision.estimated_vram_mb,
            "num_ctx": decision.num_ctx,
            "alternatives": decision.alternatives,
            # Champs du système de décision (2026-10-09), lus avec défaut :
            # un routeur substitué qui ne les porte pas reste servi.
            **{champ: getattr(decision, champ, defaut) for champ, defaut in (
                ("decision_id", ""), ("policy_version", None),
                ("calibrated_confidence", None), ("estimates_source", "ESTIMATED"),
                ("served_quantization", None), ("quantization_source", "estimated_heuristic"),
                ("context", {}), ("pareto", {}), ("rejected", []))},
        },
    }


def handle_get_history(limit: int = 20) -> dict[str, Any]:
    """GET /models/history — depuis le journal persistant des décisions.
    Avant, une liste de processus que chaque redémarrage vidait."""
    decisions = _get_decision_service().store.decisions(limit=limit)
    return {
        "success": True,
        "decisions": [
            {
                "decision_id": d["decision_id"], "kind": d.get("kind"),
                "model_id": (d.get("selected") or {}).get("model_id", ""),
                "model_name": (d.get("selected") or {}).get("model_id", ""),
                "runtime": (d.get("selected") or {}).get("runtime", ""),
                "confidence": d.get("confidence"),
                "reason": d.get("reason", ""),
                "estimated_latency_ms": (d.get("estimates") or {}).get("latency_ms"),
                "created_at": d.get("created_at"),
                "success": (d.get("outcome") or {}).get("success"),
            }
            for d in decisions
        ],
    }


def handle_get_performance(model_id: str = "") -> dict[str, Any]:
    """GET /models/performance"""
    profiler = _get_profiler()
    analyzer = _get_analyzer()
    if model_id:
        profile = profiler.get_profile(model_id)
        if not profile:
            return {"success": False, "error": f"Model {model_id} not found"}
        records = profiler.get_performance_history(model_id)
        # Le score qui classe ce modèle — historique compris — et pas un
        # second calcul sans historique (il différait du classement dès le
        # premier run enregistré).
        breakdown = profiler.score_breakdown(profile)
        return {
            "success": True,
            "model_id": model_id,
            "score": round(breakdown["score"], 3),
            "score_breakdown": breakdown,
            "profile": {
                "name": profile.name,
                "parameters_b": profile.parameters_b,
                "vram_mb": profile.vram_required_mb,
                "tps": profile.tokens_per_second,
                "task_scores": profile.task_scores,
                "success_rate": round(profile.success_rate, 3),
                "total_runs": profile.total_runs,
            },
            "benchmark_summary": analyzer.get_benchmark_summary(model_id),
            "recent_runs": records[-10:],
        }
    return {
        "success": True,
        "data": profiler.get_stats(),
    }


def handle_get_knowledge(task_type: str = "") -> dict[str, Any]:
    """GET /models/knowledge

    ModelMemoryAdapter's decision-pattern cache — see its module docstring
    for what this is (and isn't: not the real Unified Memory/Knowledge
    Graph). ``task_type`` optionally asks "which real model has actually
    won most often for this task type" rather than the ranking's
    pre-execution estimate.
    """
    memory = _get_memory()
    result: dict[str, Any] = {"success": True, "stats": memory.get_stats()}
    if task_type:
        result["best_model_for_task"] = memory.get_best_model_for_task(task_type)
        result["relations"] = memory.query_knowledge_graph(target=task_type)
    return result


def handle_get_evolution(threshold: float = 0.7, suggest_for: str = "") -> dict[str, Any]:
    """GET /models/evolution

    Read-only diagnostic from ModelEvolutionAdapter (HOS-065B), computed
    entirely from ModelProfiler's real, execution-fed data — detect_under
    performing_models()/suggest_model_replacement() never touch
    PerformanceAnalyzer's benchmark summaries (BenchmarkScheduler's
    simulated numbers, see its module docstring), so nothing fabricated
    reaches this response.

    update_weights() is deliberately not exposed here: ModelProfile.
    overall_score has fixed coefficients (see model_intelligence_models.py)
    that never read these weights, so wiring a weight-update loop without a
    validated signal for "better" would be a behaviour change dressed as a
    fix, not the read-only visibility this endpoint is for.
    """
    adapter = _get_evolution_adapter()
    result: dict[str, Any] = {
        "success": True,
        "underperforming": adapter.detect_underperforming_models(threshold),
    }
    if suggest_for:
        result["suggestion"] = adapter.suggest_model_replacement(suggest_for)
    return result


def handle_get_cloud_status() -> dict[str, Any]:
    """GET /models/cloud/status

    Honest, read-only visibility into OpenRouter cloud escalation (HOS-066C)
    — whether it is configured at all, whether Aegis authorizes it *right
    now* at the current autonomy level, and the real cached catalogue/quota
    state. Deliberately does not trigger a fresh network call on every
    request: quota/catalogue are read from CloudModelCatalog's own cache
    (refreshed on an actual cloud-eligible recommendation, see
    AdaptiveRouter._try_cloud_recommendation), so checking status never
    itself spends quota or adds latency.
    """
    catalog = _get_cloud_catalog()
    if catalog is None:
        return {
            "success": True,
            "configured": False,
            "authorized": False,
            "message": "OPENROUTER_API_KEY is not set — cloud escalation is disabled; every task runs local.",
        }
    authorized = _cloud_authorized()
    status = catalog.status()
    return {
        "success": True,
        "configured": True,
        "authorized": authorized,
        "message": (
            "Cloud escalation is reachable." if authorized else
            "A key is configured, but Aegis does not currently authorize cloud_inference "
            "(needs autonomy_level 'high' in config/security.yaml, or per-request approval) — "
            "every task still runs local."
        ),
        **status,
    }


# ── HTTP surface ─────────────────────────────────────────────
# Thin delegation to the handlers above (HOS-066B). The docstrings on those
# handlers already declared these paths under /models; that prefix is used here
# so the intended contract is what gets served.

router = APIRouter(prefix="/models", tags=["model-intelligence"])


def create_model_intelligence_routes(adaptive_router: AdaptiveRouter) -> APIRouter:
    """Bind the container-owned AdaptiveRouter to these routes.

    Seeds the module singleton so the lazy accessors below return the container's
    instance instead of building a second, unwired one.
    """
    global _router
    _router = adaptive_router
    _brancher_mesures(adaptive_router)
    return router


@router.get("")
async def get_intelligence() -> dict[str, Any]:
    return handle_get_intelligence()


@router.get("/ranking")
async def get_ranking(
    task_type: str = Query(""),
    limit: int = Query(100, ge=1, le=200),
) -> dict[str, Any]:
    return handle_get_ranking(task_type, limit)


@router.post("/recommend")
async def recommend(payload: dict = Body(...)) -> dict[str, Any]:
    # HOS-071: accepts "task_description" (the documented/API-shape name,
    # matching handle_recommend's own parameter) and "description" (what
    # the Cockpit's Recommend tab actually sends) — found via audit that
    # the Cockpit's payload key never matched what this route read, so
    # every real click silently recommended for an empty string regardless
    # of what the user typed. Both are accepted rather than picking one and
    # leaving the other caller's text still lost.
    description = payload.get("task_description") or payload.get("description") or ""
    raw_max_vram = payload.get("max_vram_mb")
    return handle_recommend(
        task_description=description,
        language=payload.get("language", "python"),
        max_vram_mb=int(raw_max_vram) if raw_max_vram is not None else None,
        task_type=payload.get("task_type", ""),
    )


@router.get("/history")
async def get_history(limit: int = Query(20, ge=1, le=200)) -> dict[str, Any]:
    return handle_get_history(limit)


@router.get("/performance")
async def get_performance(model_id: str = Query("")) -> dict[str, Any]:
    return handle_get_performance(model_id)


# 2026-11-13 : `GET /models/knowledge` retirée (dette d'orphelins, aucun appelant).


@router.get("/evolution")
async def get_evolution(
    threshold: float = Query(0.7, ge=0.0, le=1.0),
    suggest_for: str = Query(""),
) -> dict[str, Any]:
    return handle_get_evolution(threshold, suggest_for)


@router.get("/cloud/status")
async def get_cloud_status() -> dict[str, Any]:
    return handle_get_cloud_status()



# ── Catalogue mesuré (HOS-107/108) ───────────────────────────────────────
#
# Distinct des routes ci-dessus, qui exposent les heuristiques et les
# prédictions du ModelProfiler. Celles-ci ne rendent que des mesures
# réelles : chaque note vient d'une campagne qui a fait tourner le modèle,
# et le détail brut de l'échec est conservé à côté du chiffre. Un score
# sans son justificatif redevient une opinion.


def handle_get_catalogue() -> dict[str, Any]:
    """GET /models/catalogue — un objet par modèle, notes par axe.

    ``notes`` porte None pour un axe non mesuré, jamais 0 : un modèle
    jamais testé passerait sinon pour mauvais dans l'onglet Modèles.
    """
    from backend.model_intelligence.bench_score import noter_modele
    from backend.model_intelligence.bench_store import AXES, BenchStore

    entrees = []
    for entree in BenchStore().catalogue():
        entrees.append({
            "model": entree["model"],
            "measured_at": entree["measured_at"],
            "axes": entree["axes"],
            "notes": noter_modele(entree["axes"]),
        })
    return {"success": True, "axes": list(AXES), "models": entrees,
            "total": len(entrees)}


def handle_post_campagne(model: str, mode: str = "quick", force: bool = False) -> dict[str, Any]:
    """POST /models/catalogue/campagne — enchaîne les rôles de la Hermes
    Benchmark Suite qui nourrissent le catalogue, sans refaire ceux déjà
    mesurés (`force` pour les rejouer explicitement). 409 si une campagne
    tourne déjà — même refus que `BenchmarkEngine.start`."""
    from backend.model_intelligence.campagne_catalogue import (
        CampagneDejaEnCoursError, get_campagne_catalogue,
    )

    try:
        etat = get_campagne_catalogue().lancer(model, mode=mode, force=force)
    except CampagneDejaEnCoursError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"success": True, **etat.to_dict()}


def handle_get_campagne() -> dict[str, Any]:
    """GET /models/catalogue/campagne — l'état de la dernière campagne
    (ou aucune)."""
    from backend.model_intelligence.campagne_catalogue import get_campagne_catalogue

    etat = get_campagne_catalogue().etat_actuel()
    return {"success": True, "actif": etat is not None, **(etat.to_dict() if etat else {})}


def handle_post_campagne_annuler() -> dict[str, Any]:
    from backend.model_intelligence.campagne_catalogue import get_campagne_catalogue

    annulee = get_campagne_catalogue().annuler()
    return {"success": True, "annulee": annulee}


def handle_delete_catalogue_model(model: str) -> dict[str, Any]:
    """DELETE /models/catalogue/{model} — oublier toutes les mesures d'un
    modèle (onglet Personnalisation, 2026-10-09) : une config qui change
    (contexte, KV, MTP…) rend le verdict existant trompeur jusqu'à la
    prochaine campagne. Idempotent : supprimer un modèle déjà absent du
    catalogue rend `supprime: 0`, pas une erreur."""
    from backend.model_intelligence.bench_store import BenchStore

    n = BenchStore().forget(model)
    return {"success": True, "model": model, "supprime": n}


def handle_delete_catalogue_axe(model: str, axe: str) -> dict[str, Any]:
    """DELETE /models/catalogue/{model}/{axe} — oublier une seule mesure,
    quand les autres axes restent valides sous la nouvelle config."""
    from backend.model_intelligence.bench_store import AXES, BenchStore

    if axe not in AXES:
        raise HTTPException(404, f"axe inconnu : {axe!r} — attendus {list(AXES)}")
    ok = BenchStore().forget_axis(model, axe)
    return {"success": True, "model": model, "axe": axe, "supprime": ok}


def handle_get_candidats(axe: str, note_minimale: int = 1) -> dict[str, Any]:
    """GET /models/catalogue/candidats — qui peut faire une tâche de cet axe.

    Rend la liste classée, pas la décision : deux modèles à note identique
    en code peuvent différer d'un facteur 7 en temps (mesuré), et c'est au
    routage d'arbitrer avec le coût.
    """
    from backend.model_intelligence.bench_score import meilleur_pour
    from backend.model_intelligence.bench_store import BenchStore

    classes = meilleur_pour(BenchStore().catalogue(), axe, note_minimale)
    return {"success": True, "axe": axe, "note_minimale": note_minimale,
            "candidats": [{"model": m, "note": n} for m, n in classes]}


@router.get("/catalogue")
async def get_catalogue() -> dict[str, Any]:
    return handle_get_catalogue()


class CampagneRequest(BaseModel):
    model: str
    mode: str = "quick"
    force: bool = False


@router.post("/catalogue/campagne")
async def post_campagne(body: CampagneRequest) -> dict[str, Any]:
    return handle_post_campagne(body.model, body.mode, body.force)


@router.get("/catalogue/campagne")
async def get_campagne() -> dict[str, Any]:
    return handle_get_campagne()


@router.post("/catalogue/campagne/annuler")
async def post_campagne_annuler() -> dict[str, Any]:
    return handle_post_campagne_annuler()


@router.delete("/catalogue/{model}")
async def delete_catalogue_model(model: str) -> dict[str, Any]:
    return handle_delete_catalogue_model(model)


@router.delete("/catalogue/{model}/{axe}")
async def delete_catalogue_axe(model: str, axe: str) -> dict[str, Any]:
    return handle_delete_catalogue_axe(model, axe)


@router.get("/catalogue/candidats")
async def get_candidats(
    axe: str = Query(...),
    note_minimale: int = Query(1, ge=0, le=100),
) -> dict[str, Any]:
    return handle_get_candidats(axe, note_minimale)
