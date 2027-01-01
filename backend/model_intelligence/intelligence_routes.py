"""`/intelligence/*` — lire le système de décision, et piloter ce qui se pilote.

Ces routes **ne décident rien**. Elles lisent le journal de décisions
(`intel_decision`), les mesures par configuration, la calibration, la
dérive, les politiques de score et le journal d'évolution ; les seules
écritures sont des gestes d'opérateur nommés (approuver, rejeter,
appliquer, défaire, acquitter, configurer le shadow) — et chacun passe par
le module qui en a l'autorité. Aucun benchmark n'est lancé d'ici : un
affichage ne doit jamais coûter une inférence.

La vue « frontière » d'une décision est celle **qu'elle a calculée**,
relue dans le journal ; recalculer ici une frontière fraîche ferait de ce
module un second appelant du routeur (`test_autorite_unique_de_routage`).
Pour une frontière fraîche, `POST /models/recommend` (journalisée
`advisory`).
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, Body, HTTPException, Query

logger = logging.getLogger("hermes_os.model_intelligence.intelligence_routes")

router = APIRouter(prefix="/intelligence", tags=["intelligence"])

DECISIONS_JUGEES = ("primary", "retry", "cloud_fallback")

_evolution_ledger: Any = None
_shadow: Any = None


def _mi() -> Any:
    from backend.model_intelligence import routes as mi_routes

    return mi_routes


def _service() -> Any:
    return _mi()._get_decision_service()  # noqa: SLF001


def _store() -> Any:
    return _service().store


def get_evolution_ledger() -> Any:
    global _evolution_ledger
    if _evolution_ledger is None:
        from backend.evolution.intelligence_evolution import IntelligenceEvolution, aegis_gate_reel

        _evolution_ledger = IntelligenceEvolution(_store(), _mi()._get_policy_store(),  # noqa: SLF001
                                                  aegis_gate=aegis_gate_reel())
    return _evolution_ledger


def set_evolution_ledger(ledger: Any) -> None:
    global _evolution_ledger
    _evolution_ledger = ledger


def get_shadow() -> Any:
    global _shadow
    if _shadow is None:
        from .shadow import ShadowController

        _shadow = ShadowController(_store())
        _service().set_shadow(_shadow)
    return _shadow


def set_shadow(controller: Any) -> None:
    global _shadow
    _shadow = controller
    _service().set_shadow(controller)


# ── lecture ──────────────────────────────────────────────────────────

def _resume(d: dict[str, Any]) -> dict[str, Any]:
    sortie = d.get("outcome") or {}
    sel = d.get("selected") or {}
    return {
        "decision_id": d["decision_id"], "created_at": d.get("created_at"), "kind": d.get("kind"),
        "task": d.get("task") or {}, "model": sel.get("model_id"), "runtime": sel.get("runtime"),
        "num_ctx": sel.get("num_ctx"), "policy_version": d.get("policy_version"),
        "confidence": d.get("confidence"), "calibrated_confidence": d.get("calibrated_confidence"),
        "estimates_source": (d.get("estimates") or {}).get("source"),
        "outcome": None if not sortie else {
            "success": sortie.get("success"), "executed_model": sortie.get("executed_model"),
            "override": bool(sortie.get("override")), "duration_ms": sortie.get("duration_ms"),
            "regret": (sortie.get("regret") or {}).get("regret"),
            "regret_basis": (sortie.get("regret") or {}).get("basis"),
        },
    }


def trace(d: dict[str, Any]) -> list[dict[str, Any]]:
    """La décision racontée étape par étape, avec ce que chaque étape savait."""
    sel = d.get("selected") or {}
    ctx = d.get("context") or {}
    sortie = d.get("outcome") or {}
    etapes = [
        {"step": "task", "label": "Tâche reçue", "data": d.get("task") or {}},
        {"step": "context_budget", "label": "Budget de contexte",
         "data": d.get("context_budget"), "basis": "ESTIMATED" if d.get("context_budget") else "NOT_MEASURED"},
        {"step": "filters", "label": "Candidats écartés", "data": d.get("rejected") or []},
        {"step": "scoring", "label": f"Score — politique v{d.get('policy_version')}",
         "data": d.get("candidates") or []},
        {"step": "pareto", "label": "Frontière de Pareto", "data": d.get("pareto") or {}},
        {"step": "selection", "label": "Choix", "data": sel, "reason": d.get("reason")},
        {"step": "context", "label": "Fenêtres de contexte", "data": ctx},
        {"step": "estimates", "label": "Estimations", "data": d.get("estimates") or {},
         "basis": (d.get("estimates") or {}).get("source", "ESTIMATED")},
        {"step": "confidence", "label": "Confiance",
         "data": {"raw": d.get("confidence"), "calibrated": d.get("calibrated_confidence"),
                  "calibration_verdict": d.get("calibration_verdict")}},
        {"step": "admission", "label": "Ressources au moment de la décision",
         "data": d.get("resources") or {}},
    ]
    if sortie:
        etapes.append({"step": "outcome", "label": "Résultat réel", "data": sortie, "basis": "MEASURED"})
        if sortie.get("learning"):
            etapes.append({"step": "learning", "label": "Ce qui a été appris", "data": sortie["learning"]})
    else:
        etapes.append({"step": "outcome", "label": "Résultat réel", "data": None, "basis": "PENDING"})
    return etapes


def _vram() -> dict[str, Any]:
    mi = _mi()
    libre, total = mi._real_vram_mb(), mi._real_vram_mb(total=True)  # noqa: SLF001
    return {"free_mb": libre, "total_mb": total,
            "basis": "MEASURED" if total else "NOT_MEASURED"}


def _actif() -> dict[str, Any]:
    try:
        from backend.runtime.execution_lease import get_execution_scheduler

        actifs = get_execution_scheduler().etat()["actifs"]
    except Exception:
        actifs = []
    if not actifs:
        return {"model": None, "runtime": None, "num_ctx": None, "source": None,
                "state": "idle"}
    b = actifs[0]
    return {"model": b.get("model"), "runtime": b.get("runtime_id"), "num_ctx": b.get("num_ctx"),
            "source": b.get("source"), "state": "serving", "leases": len(actifs)}


def handle_overview() -> dict[str, Any]:
    service, store = _service(), _store()
    recentes = store.decisions(limit=10)
    derives = store.drifts(status="open", limit=20)
    evolutions = store.evolutions(limit=200)
    par_statut: dict[str, int] = {}
    for e in evolutions:
        par_statut[e["status"]] = par_statut.get(e["status"], 0) + 1
    from .scoring_policy import politique_active

    politique = politique_active()
    return {
        "active": _actif(), "vram": _vram(),
        "policy": {"version": politique.version, "weights": politique.weights,
                   "provenance": politique.provenance},
        "calibration": service.calibration(),
        "routing_health": service.routing_health(),
        "learning_trend": service.learning_trend(),
        "recent_decisions": [_resume(d) for d in recentes],
        "drift_alerts": derives,
        "evolution": {"by_status": par_statut,
                      "pending_approval": [e for e in evolutions if e["status"] in ("detected", "simulated")][:10]},
        "counts": {"decisions": store.count_decisions(), "relations": store.count_relations()},
        "generated_at": time.time(),
    }


@router.get("/overview")
async def overview() -> dict[str, Any]:
    return handle_overview()


@router.get("/decisions")
async def decisions(limit: int = Query(50, ge=1, le=500), model: str = Query(""),
                    task_type: str = Query(""), mission_id: str = Query(""),
                    judged: bool = Query(False)) -> dict[str, Any]:
    lignes = _store().decisions(limit=limit, model=model, task_type=task_type,
                                mission_id=mission_id, with_outcome=judged or None)
    return {"decisions": [_resume(d) for d in lignes], "total": _store().count_decisions()}


@router.get("/decisions/{decision_id}")
async def decision(decision_id: str) -> dict[str, Any]:
    d = _store().decision(decision_id)
    if d is None:
        raise HTTPException(404, "décision inconnue")
    enfants = [_resume(x) for x in _store().decisions(limit=20, task_id=(d.get("task") or {}).get("task_id") or "-")
               if x.get("parent_id") == decision_id]
    return {"decision": d, "trace": trace(d), "children": enfants,
            "shadows": _store().shadows(decision_id=decision_id)}


@router.get("/calibration")
async def calibration() -> dict[str, Any]:
    return _service().calibration()


@router.get("/routing-health")
async def routing_health() -> dict[str, Any]:
    return {**_service().routing_health(), "trend": _service().learning_trend()}


@router.get("/measures")
async def measures(model: str = Query(""), include_stale: bool = Query(False)) -> dict[str, Any]:
    """Les mesures par configuration (modèle × runtime × quantification ×
    contexte), MEASURED seulement. Aucune estimation heuristique ne s'y
    mélange (l'ancien `/models/optimize` a été retiré : coefficients fixes,
    rien de mesuré)."""
    from .config_measures import summarize

    lignes = [summarize(m) for m in _store().config_measures(model)]
    if not include_stale:
        lignes = [m for m in lignes if not m.get("stale")]
    return {"measures": lignes, "basis": "MEASURED"}


@router.get("/drift")
async def drift(status: str = Query(""), model: str = Query("")) -> dict[str, Any]:
    return {"drifts": _store().drifts(status=status, model=model)}


@router.post("/drift/scan")
async def drift_scan() -> dict[str, Any]:
    """Relire la configuration servie de chaque modèle profilé et la
    comparer à son empreinte. Lecture de catalogue seulement — aucune
    inférence, aucun chargement."""
    from . import drift as _drift
    from .served_config import served_configuration

    detectees = []
    for profil in _mi()._get_profiler().list_profiles():  # noqa: SLF001
        conf = served_configuration(profil.model_id)
        evt = _drift.observe(_store(), profil.model_id, conf)
        if evt:
            detectees.append(evt)
    return {"detected": detectees, "scanned_at": time.time()}


@router.post("/drift/{drift_id}/acknowledge")
async def drift_ack(drift_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    from . import drift as _drift

    par = str(payload.get("by") or "").strip()
    if not par:
        raise HTTPException(422, "acquitter une dérive exige un nom")
    d = _drift.acknowledge(_store(), drift_id, by=par, note=str(payload.get("note") or ""))
    if d is None:
        raise HTTPException(404, "dérive inconnue")
    return d


@router.get("/policy")
async def policy() -> dict[str, Any]:
    ps = _mi()._get_policy_store()  # noqa: SLF001
    return {"active": ps.active().to_dict(), "history": [p.to_dict() for p in ps.history()]}


@router.post("/policy/propose")
async def policy_propose(payload: dict = Body(...)) -> dict[str, Any]:
    """Une proposition de poids entre dans le journal d'évolution à DETECTED ;
    elle ne touche le routage qu'après rejeu, approbation nommée et
    application."""
    poids = payload.get("weights") or {}
    raison = str(payload.get("reason") or "").strip()
    if not raison:
        raise HTTPException(422, "une proposition dit pourquoi")
    try:
        return get_evolution_ledger().propose_scoring_policy(poids, reason=raison,
                                                             provenance=str(payload.get("by") or "operator"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ── évolution ────────────────────────────────────────────────────────

def _jugees() -> list[dict[str, Any]]:
    return _store().decisions(limit=500, with_outcome=True, kinds=DECISIONS_JUGEES)


def _geste(fn: Any) -> dict[str, Any]:
    from backend.evolution.intelligence_evolution import TransitionInterdite

    try:
        return fn()
    except KeyError as exc:
        raise HTTPException(404, f"proposition inconnue : {exc}") from exc
    except TransitionInterdite as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evolution")
async def evolution_list(status: str = Query("")) -> dict[str, Any]:
    return {"proposals": get_evolution_ledger().list(status),
            "statuses": ["detected", "simulated", "approved", "applied", "verified",
                         "rolled_back", "rejected", "failed"]}


@router.get("/evolution/{proposal_id}")
async def evolution_get(proposal_id: str) -> dict[str, Any]:
    return _geste(lambda: get_evolution_ledger().get(proposal_id))


@router.post("/evolution/detect-from-regret")
async def evolution_from_regret() -> dict[str, Any]:
    rec = get_evolution_ledger().propose_from_regret(_jugees())
    return {"proposal": rec, "reason": None if rec else "pas assez de regret évaluable ou pas de tendance"}


@router.post("/evolution/{proposal_id}/simulate")
async def evolution_simulate(proposal_id: str) -> dict[str, Any]:
    return _geste(lambda: get_evolution_ledger().simulate(proposal_id, _jugees()))


@router.post("/evolution/{proposal_id}/validate")
async def evolution_validate(proposal_id: str) -> dict[str, Any]:
    return _geste(lambda: get_evolution_ledger().validate(proposal_id))


def _par(payload: dict[str, Any]) -> str:
    par = str(payload.get("by") or "").strip()
    if not par:
        raise HTTPException(422, "ce geste exige un nom d'opérateur")
    return par


@router.post("/evolution/{proposal_id}/approve")
async def evolution_approve(proposal_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    par = _par(payload)
    return _geste(lambda: get_evolution_ledger().approve(proposal_id, by=par,
                                                         note=str(payload.get("note") or "")))


@router.post("/evolution/{proposal_id}/reject")
async def evolution_reject(proposal_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    par = _par(payload)
    return _geste(lambda: get_evolution_ledger().reject(proposal_id, by=par,
                                                        reason=str(payload.get("reason") or "")))


@router.post("/evolution/{proposal_id}/apply")
async def evolution_apply(proposal_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    par = _par(payload)
    return _geste(lambda: get_evolution_ledger().apply(proposal_id, by=par, decisions=_jugees()))


@router.post("/evolution/{proposal_id}/verify")
async def evolution_verify(proposal_id: str) -> dict[str, Any]:
    return _geste(lambda: get_evolution_ledger().verify(proposal_id, _jugees()))


@router.post("/evolution/{proposal_id}/rollback")
async def evolution_rollback(proposal_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    par = _par(payload)
    return _geste(lambda: get_evolution_ledger().rollback(proposal_id, by=par,
                                                          reason=str(payload.get("reason") or "")))


# ── capacités et shadow ──────────────────────────────────────────────

@router.get("/capabilities")
async def capabilities(refresh: bool = Query(False)) -> dict[str, Any]:
    from .capabilities import catalogue

    return catalogue(rafraichir=refresh)


@router.get("/shadow")
async def shadow_state(decision_id: str = Query("")) -> dict[str, Any]:
    ctl = get_shadow()
    return {"policy": ctl.policy.to_dict(), "eligibility": ctl.eligibility(),
            "runs": _store().shadows(decision_id=decision_id), "experimental": True}


@router.post("/shadow/config")
async def shadow_config(payload: dict = Body(...)) -> dict[str, Any]:
    champs = {k: payload.get(k) for k in ("enabled", "sample_rate", "max_per_hour",
                                          "max_per_day", "timeout_s")}
    if champs.get("sample_rate") is not None and not 0.0 <= float(champs["sample_rate"]) <= 1.0:
        raise HTTPException(422, "sample_rate ∈ [0, 1]")
    return {"policy": get_shadow().configure(**champs).to_dict()}


@router.post("/shadow/run")
async def shadow_run(payload: dict = Body(...)) -> dict[str, Any]:
    import asyncio

    decision_id, model = str(payload.get("decision_id") or ""), str(payload.get("model") or "")
    if not decision_id or not model:
        raise HTTPException(422, "decision_id et model requis")
    return await asyncio.to_thread(get_shadow().run_now, decision_id, model)


def create_intelligence_routes(on_event: Optional[Any] = None) -> APIRouter:
    if on_event is not None:
        _mi().set_decision_event_sink(on_event)
        get_evolution_ledger()._on_event = on_event  # noqa: SLF001
    get_shadow()
    return router


__all__ = ["create_intelligence_routes", "get_evolution_ledger", "get_shadow", "router", "trace"]
