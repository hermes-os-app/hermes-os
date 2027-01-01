"""REST surface for the Hermes Benchmark Suite — Models → Benchmark.

Thin delegation to BenchmarkEngine, same pattern
model_intelligence/routes.py already uses: handlers first (testable
without HTTP), then the FastAPI router as a thin wrapper.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from backend.benchmark_suite.engine import BenchmarkAlreadyRunningError, get_benchmark_engine
from backend.benchmark_suite.evidence import evidence_for, latest_evidence
from backend.benchmark_suite.qualification import (
    QualificationGates, compare_candidate, qualify,
)
from backend.benchmark_suite.schema import Mode, Role
from backend.benchmark_suite.store import BenchmarkStore

router = APIRouter(prefix="/models/benchmark-suite", tags=["benchmark-suite"])


def _get_store() -> BenchmarkStore:
    """Same store the (possibly monkeypatched, see test_benchmark_suite_
    routes.py) engine already writes to — evidence/qualification are a
    read-only projection over it (see evidence.py), never a second store
    to keep in sync. Resolved fresh on every call, exactly like every
    other handler in this module calling get_benchmark_engine() — a
    cached reference here would survive past whatever engine a test
    swapped in."""
    return get_benchmark_engine()._store  # noqa: SLF001 - same process, same store


def _evidence_dict(ev: Any) -> dict[str, Any]:
    if ev is None:
        return None
    d = dict(ev.__dict__)
    d["qualification_status"] = ev.qualification_status.value
    return d


def _verdict_dict(verdict: Any) -> dict[str, Any]:
    return {
        "model": verdict.model, "role": verdict.role, "status": verdict.status.value,
        "gates": [{"name": g.name, "passed": g.passed, "detail": g.detail} for g in verdict.gates],
        "reasons": verdict.reasons,
        "evidence": _evidence_dict(verdict.evidence),
    }


def handle_get_evidence(model: str, role: str) -> dict[str, Any]:
    ev = evidence_for(_get_store(), model=model, role=role)
    return {"success": True, "evidence": _evidence_dict(ev)}


def handle_get_evidence_list(role: str = "") -> dict[str, Any]:
    return {"success": True, "evidence": [
        _evidence_dict(ev) for ev in latest_evidence(_get_store(), role=role or None)
    ]}


def handle_get_qualification(model: str, role: str) -> dict[str, Any]:
    ev = evidence_for(_get_store(), model=model, role=role)
    verdict = qualify(model, role, ev, QualificationGates())
    return {"success": True, "qualification": _verdict_dict(verdict)}


def handle_get_compare_candidate(candidate: str, incumbent: str, role: str) -> dict[str, Any]:
    store = _get_store()
    candidate_ev = evidence_for(store, model=candidate, role=role)
    incumbent_ev = evidence_for(store, model=incumbent, role=role)
    result = compare_candidate(
        candidate, incumbent, role, candidate_ev, incumbent_ev, QualificationGates())
    return {
        "success": True,
        "candidate": _verdict_dict(result.candidate),
        "incumbent": _verdict_dict(result.incumbent),
        "comparable": result.comparable,
        "comparability_reason": result.comparability_reason,
        "deltas": result.deltas,
        "recommended": result.recommended,
    }


def _role(value: str) -> Role:
    try:
        return Role(value)
    except ValueError as exc:
        raise ValueError(
            f"unknown role {value!r} — known: {[r.value for r in Role]}"
        ) from exc


def handle_get_roles() -> dict[str, Any]:
    from backend.benchmark_suite.profiles import fleet_models

    return {"success": True, "roles": get_benchmark_engine().roles(),
            "fleet": fleet_models()}


def handle_post_run(
    role: str, mode: str, model: str, *, num_ctx: int | None = None,
    max_tokens: int = 1024, think: bool | None = None,
    reasoning_effort: str | None = None,
    reasoning_budget_tokens: int | None = None,
) -> dict[str, Any]:
    engine = get_benchmark_engine()
    try:
        run_id = engine.start(
            role=_role(role), mode=Mode(mode), model=model,
            num_ctx=num_ctx, max_tokens=max_tokens, think=think,
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        )
    except BenchmarkAlreadyRunningError as exc:
        return {"success": False, "error": str(exc)}
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    return {"success": True, "run_id": run_id}


#: Ce que l'interface doit savoir d'une suite pour la proposer honnêtement.
SUITES_RECONNUES_INFO = {
    "toolcall15": {
        "nom": "ToolCall-15", "scenarios": 15, "licence": "MIT",
        "source": "https://github.com/stevibe/ToolCall-15",
        "unite": "score 0-100 (moyenne des 5 catégories), comme la référence",
    },
    "doc_qa": {
        "nom": "doc_qa (OpenJarvis)", "scenarios": 30, "licence": "Apache-2.0",
        "source": "https://github.com/open-jarvis/OpenJarvis",
        "unite": "% de tâches réussies, comme la référence ; juge LFM2.5-2.6B CPU",
    },
    "tau2_airline": {
        "nom": "τ²-bench airline", "scenarios": 50, "licence": "MIT",
        "source": "https://github.com/sierra-research/tau2-bench",
        "unite": "pass^1 en %, comme la référence ; utilisateur simulé Qwen3-4B CPU (pas GPT-4.1)",
    },
    "terminal_bench": {
        "nom": "Terminal-Bench core 0.1.1", "scenarios": 80, "licence": "Apache-2.0",
        "source": "https://github.com/laude-institute/terminal-bench",
        "unite": "% de tâches résolues, agent terminus-2, un conteneur Docker rootless par tâche",
    },
}


def handle_get_reconnues(suite: str = "", limit: int = 50) -> dict[str, Any]:
    engine = get_benchmark_engine()
    return {"success": True, "suites": SUITES_RECONNUES_INFO,
            "historique": engine.reconnues().historique(suite=suite or None, limite=limit)}


def handle_post_reconnue(suite: str, model: str, *, num_ctx: int | None = None,
                         max_tokens: int = 4096) -> dict[str, Any]:
    if not model:
        return {"success": False, "error": "modèle requis"}
    try:
        run_id = get_benchmark_engine().start_reconnue(
            suite=suite, model=model, num_ctx=num_ctx, max_tokens=max_tokens)
    except (BenchmarkAlreadyRunningError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    return {"success": True, "run_id": run_id}


def handle_get_reconnue(run_id: str) -> dict[str, Any]:
    run = get_benchmark_engine().reconnues().lire(run_id)
    return {"success": run is not None, "run": run}


def handle_get_active() -> dict[str, Any]:
    active = get_benchmark_engine().active()
    return {"success": True, "active": active}


def handle_post_cancel(run_id: str) -> dict[str, Any]:
    cancelled = get_benchmark_engine().cancel(run_id)
    return {"success": cancelled, "run_id": run_id}


def handle_get_history(role: str = "", model: str = "", mode: str = "",
                       limit: int = 50) -> dict[str, Any]:
    engine = get_benchmark_engine()
    return {"success": True, "runs": engine.history(
        role=role or None, model=model or None, mode=mode or None, limit=limit)}


def handle_get_run(run_id: str) -> dict[str, Any]:
    run = get_benchmark_engine().get_run(run_id)
    if run is None:
        return {"success": False, "error": f"no such run: {run_id}"}
    return {"success": True, "run": run}


def handle_get_run_tasks(run_id: str) -> dict[str, Any]:
    return {"success": True, "tasks": get_benchmark_engine().get_tasks(run_id)}


def handle_get_compare(run_ids: list[str]) -> dict[str, Any]:
    return {"success": True, **get_benchmark_engine().compare(run_ids)}


# ── HTTP surface ─────────────────────────────────────────────

@router.get("/roles")
async def get_roles() -> dict[str, Any]:
    return handle_get_roles()


@router.post("/runs")
async def post_run(payload: dict = Body(...)) -> dict[str, Any]:
    return handle_post_run(
        role=str(payload.get("role") or ""),
        mode=str(payload.get("mode") or "quick"),
        model=str(payload.get("model") or ""),
        num_ctx=payload.get("num_ctx"),
        max_tokens=int(payload.get("max_tokens") or 1024),
        think=payload.get("think"),
        reasoning_effort=payload.get("reasoning_effort"),
        reasoning_budget_tokens=payload.get("reasoning_budget_tokens"),
    )


@router.get("/reconnues")
async def get_reconnues(suite: str = Query(""),
                        limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return handle_get_reconnues(suite, limit)


@router.post("/reconnues/runs")
async def post_reconnue(payload: dict = Body(...)) -> dict[str, Any]:
    return handle_post_reconnue(
        str(payload.get("suite") or ""), str(payload.get("model") or ""),
        num_ctx=payload.get("num_ctx"),
        max_tokens=int(payload.get("max_tokens") or 4096))


@router.get("/reconnues/runs/{run_id}")
async def get_reconnue(run_id: str) -> dict[str, Any]:
    return handle_get_reconnue(run_id)


@router.get("/active")
async def get_active() -> dict[str, Any]:
    return handle_get_active()


@router.post("/runs/{run_id}/cancel")
async def post_cancel(run_id: str) -> dict[str, Any]:
    return handle_post_cancel(run_id)


@router.get("/runs")
async def get_history(
    role: str = Query(""), model: str = Query(""), mode: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    return handle_get_history(role, model, mode, limit)


@router.get("/runs/{run_id}")
async def get_run(run_id: str) -> dict[str, Any]:
    return handle_get_run(run_id)


@router.get("/runs/{run_id}/tasks")
async def get_run_tasks(run_id: str) -> dict[str, Any]:
    return handle_get_run_tasks(run_id)


@router.get("/compare")
async def get_compare(run_ids: str = Query(...)) -> dict[str, Any]:
    return handle_get_compare([r.strip() for r in run_ids.split(",") if r.strip()])


# 2026-11-13 : `GET /models/benchmark-suite/evidence` retirée (dette d'orphelins, aucun appelant).


@router.get("/evidence-list")
async def get_evidence_list(role: str = Query("")) -> dict[str, Any]:
    return handle_get_evidence_list(role)


# 2026-11-13 : `GET /models/benchmark-suite/qualification` retirée (dette d'orphelins, aucun appelant).


@router.get("/compare-candidate")
async def get_compare_candidate(
    candidate: str = Query(...), incumbent: str = Query(...), role: str = Query(...),
) -> dict[str, Any]:
    return handle_get_compare_candidate(candidate, incumbent, role)
