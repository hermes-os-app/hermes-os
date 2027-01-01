"""The (model, role) profiles the Benchmark Suite ships by default.

A profile is a *benchmarking* choice, deliberately independent of
`config/models.yaml`'s live routing (`roles:` section) — a profile here
can test a tag that has no production role at all (any fleet model, from
the Benchmark tab's selector) or test a role's current model under a *different* role than the one it's
routed for, because that is exactly what "can this model replace that one"
needs to compare. Nothing here reads `config/models.yaml`'s `roles:`
mapping — only its `llamacpp:` catalog, to size num_ctx against what the
tag can actually serve.

The mission names ten (model, role) profiles; two roles are deliberately
tested under two models each (ORCHESTRATOR, CODE, REASONING all get both
gpt-oss-20b-128k and qwen3.8-27b-iq3s-mtp-64k), which is the whole point of "un même
modèle utilisé pour plusieurs rôles doit avoir des profils et scores
séparés" — the reverse relationship, one role compared across models,
needs the same separation and gets it here for free: each (model, role)
pair is its own InferenceProfile, its own run, its own score.
"""
from __future__ import annotations

from typing import Optional

from backend.benchmark_suite.schema import InferenceProfile, Role

#: think=True for the roles config/models.yaml's own `thinking:
#: by_task_type` already turns reasoning on for (reasoning, planning,
#: code_analysis) — kept in sync rather than re-deciding it here.
_THINKING_ROLES = {Role.ORCHESTRATOR, Role.CODE, Role.REASONING}


def _num_ctx_for(tag: str, *, fallback: int = 32768) -> int:
    """The role's configured (non-max) context for this tag — the
    operational figure a benchmark should run at, not the architectural
    ceiling. Falls back rather than raising: a profile for a tag with no
    catalog entry yet (added but not measured) still needs a context to
    run at."""
    try:
        from backend.core.config import load_models_config

        entry = (load_models_config().get("llamacpp") or {}).get(tag) or {}
        return int(entry.get("context") or fallback)
    except Exception:
        return fallback


def _profile(
    model: str, role: Role, *, max_tokens: int = 1024,
    temperature: float = 0.0, top_p: Optional[float] = None,
    reasoning_effort: Optional[str] = None,
    reasoning_budget_tokens: Optional[int] = None,
) -> InferenceProfile:
    return InferenceProfile(
        model=model, role=role, num_ctx=_num_ctx_for(model),
        temperature=temperature, top_p=top_p, seed=0,
        think=(True if role in _THINKING_ROLES else False),
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        reasoning_budget_tokens=reasoning_budget_tokens,
    )


#: The ten default (model, role) profiles — see the module docstring for
#: why ORCHESTRATOR/CODE/REASONING each carry two.
DEFAULT_PROFILES: tuple[InferenceProfile, ...] = (
    _profile("lfm2.5-2.6b-125k", Role.MICRO),
    _profile("lfm2.5-24b-a2b-64k", Role.TURBO),
    # ornith-1.5-9b-192k/STANDARD removed 2026-10-09 with its GGUF (operator's
    # cleanup): the role moved to the MTP variant on 2026-09-28
    # (config/models.yaml, `standard`) but this profile was never updated to
    # follow, leaving the old GGUF installed with no role just to keep this
    # line alive.
    _profile("ornith-1.5-9b-mtp-192k", Role.STANDARD, max_tokens=2048),
    # qwen3.8-27b-iq3s-64k/STANDARD removed 2026-09-28 with its GGUF: 87.5
    # Quick, but 64k is too short a window for a standard role (operator).
    # 2026-09-28: IQ2_S + MTP at 131072 — the "27B at 128k minimum"
    # candidate against Ornith (config/models.yaml carries the sweep).
    _profile("qwen3.8-27b-iq2s-mtp-128k", Role.STANDARD, max_tokens=2048),
    # qwen3.8-27b-q2kxl-128k/STANDARD removed 2026-09-28 with its GGUF
    # (operator's cleanup): measured Full 68.8 / reliability 75.0, lost to
    # Ornith on every axis, never held a role. See CHANGELOG 2026-09-26.
    _profile("gpt-oss-20b-128k", Role.ORCHESTRATOR, max_tokens=2048),
    # 2026-09-28: the IQ3_S's MTP variant took these three profiles with
    # its roles (the plain IQ3_S left with its GGUF) — same settings; MTP
    # does not change the output. Notes below were measured on the IQ3_S.
    # qwen38-27b/ORCHESTRATOR: same reasoning-budget gap and same fix as
    # REASONING below — never had reasoning_effort/reasoning_budget_tokens
    # set. Swept low/900 vs medium/1200 in Quick mode: both global=100/
    # reliability=100/frontier=8/0 timeouts; medium/1200 measured
    # marginally faster (15.3s vs 17.1s mean/task) but on only 8 tasks,
    # against REASONING's own sweep where low/900 was the faster of three
    # combos — read as sample noise, not a real per-role optimum, so kept
    # at low/900 for both: identical quality, one setting to reason about
    # for "the same model across roles" rather than two nearly-identical
    # configs. "high" effort is not an option here either — see REASONING's
    # note: Qwen3.8's chat template only accepts {low, medium, xhigh}, and
    # rejects "high" with its own HTTP 500.
    _profile(
        "qwen3.8-27b-iq3s-mtp-64k", Role.ORCHESTRATOR, max_tokens=2048,
        reasoning_effort="low", reasoning_budget_tokens=900,
    ),
    _profile("gpt-oss-20b-128k", Role.CODE, max_tokens=4096),
    # qwen38-27b/CODE only (not ORCHESTRATOR, not REASONING — each
    # (model, role) pair is its own InferenceProfile, so this doesn't
    # touch the other two qwen38-27b profiles): without an explicit
    # reasoning_effort, Qwen3.8's chat template defaults think=True to
    # 'xhigh' (docs/MODELES.md), and without reasoning_budget_tokens
    # llama-server's own default is -1/unrestricted — together, reasoning
    # was free to consume the entire max_tokens ceiling with zero tokens
    # left for content. Measured directly against the 7 CODE tasks whose
    # max_tokens/timeout_s were already fixed (2026-09-25/26 incident):
    # 5/7 hit finish_reason=length with 0 content chars (reasoning ate
    # 100% of the budget on the worst case, code-s6-t1, 9660 reasoning
    # chars and 0 content at max_tokens=2200). 'medium' alone measurably
    # shortened reasoning on a converging task (code-s7-t2: -34% reasoning
    # chars) but did NOT bound the runaway case (code-s6-t1 stayed at
    # 100% reasoning / 0 content even under 'medium' alone) — confirming
    # reasoning_effort is a soft per-template hint, not a hard cap, and
    # that reasoning_budget_tokens is genuinely needed as the fallback,
    # not just belt-and-suspenders. reasoning_budget_tokens=1800 was
    # picked because it sits above every reasoning length actually
    # measured to converge to a correct answer under 'medium' effort
    # across all 7 concerned tasks (observed range ~1750-2350 reasoning
    # *chars*, i.e. well under 1800 *tokens*) while still being a real,
    # finite ceiling — re-run against all 7 plus 4 easy/S1-S5 spot-checks
    # (11 tasks total) with both levers set: 11/11 score=1.0,
    # finish_reason=stop, reasoning_budget_exhausted=False (the cap was
    # never even hit — 'medium' effort alone was sufficient once a finite
    # budget was also present in the request; isolating reasoning_budget
    # without 'medium' was not re-tested, so both levers are kept
    # together rather than dropping the one that "didn't fire"). Left as
    # a hard safety net for any CODE task outside this 7-task sample that
    # might still run away. code-s4-t2 (max_tokens=1800, equal to this
    # budget) is the one task where the cap can never bind before
    # max_tokens itself does — it converged anyway under 'medium' in
    # testing, but if a future task with max_tokens <= ~1800 ever
    # reintroduces this failure mode, the fix is that task's own
    # max_tokens/timeout_s, not this profile.
    _profile(
        "qwen3.8-27b-iq3s-mtp-64k", Role.CODE, max_tokens=4096,
        reasoning_effort="medium", reasoning_budget_tokens=1800,
    ),
    _profile("gpt-oss-20b-128k", Role.REASONING, max_tokens=2048),
    # qwen38-27b/REASONING never received the CODE fix (2026-09-25): every
    # prior run here had reasoning_effort=None/reasoning_budget_tokens=None,
    # including the reference this project protected specifically *with*
    # its 1 timeout (CLAUDE.md, "conserve le résultat de référence avec son
    # timeout") — that timeout was the same unbounded-reasoning symptom the
    # CODE fix addressed, just not yet applied here.
    #
    # Phase "Qwen3.8 sole model" (2026-09-25/26): swept reasoning_effort x
    # reasoning_budget_tokens in Quick mode (8 tasks) before touching Full —
    # low/900, medium/1200, medium/1600 all scored global=100/reliability=
    # 100/frontier=8 with 0 timeouts; low/900 was also the *fastest* of the
    # three (mean 21.4s/task vs 23-24s), so there was no quality-for-speed
    # tradeoff to make — the cheapest setting already saturated quality at
    # Quick scale. reasoning_effort="high" (budget 1600) is NOT usable —
    # confirmed root cause, not just observed failure: Qwen3.8's own Jinja
    # chat template rejects it outright ("Unexpected reasoning effort high.
    # Supported types are xhigh (default), medium, and low.", raised as a
    # real HTTP 500 from llama-server itself). This model's effort ladder
    # is {low, medium, xhigh} — the OpenAI-conventional "high" this project
    # first tried simply doesn't exist for it. Moot regardless: low/900
    # already dominated on every measured axis among the valid levels.
    #
    # Confirmed at Full scale (32 tasks, low/900): global=96.9,
    # reliability=100, 0 timeouts, 0 runtime_failures, frontier=8/8 (run
    # bench_ed99765f480e) — matches the old reference's global (96.9) while
    # eliminating its timeout entirely. This is now the reference.
    _profile(
        "qwen3.8-27b-iq3s-mtp-64k", Role.REASONING, max_tokens=2048,
        reasoning_effort="low", reasoning_budget_tokens=900,
    ),
    # 2026-09-28: holds the vision role (75 %). qwen3-vl-4b-64k (65.6 %) and
    # qwen3.8-27b-iq2s-vl-64k (71.9 %) left with their files.
    _profile("qwen3.5-9b-vl-128k", Role.VISION, max_tokens=1024),
)


def profiles_for_role(role: Role) -> list[InferenceProfile]:
    return [p for p in DEFAULT_PROFILES if p.role == role]


def profile_for(role: Role, model: str) -> Optional[InferenceProfile]:
    for profile in DEFAULT_PROFILES:
        if profile.role == role and profile.model == model:
            return profile
    return None


def custom_profile(
    role: Role, model: str, *, num_ctx: Optional[int] = None,
    max_tokens: int = 1024, think: Optional[bool] = None,
    temperature: float = 0.0, top_p: Optional[float] = None,
    reasoning_effort: Optional[str] = None,
    reasoning_budget_tokens: Optional[int] = None,
) -> InferenceProfile:
    """A profile for a (role, model) pair not in DEFAULT_PROFILES — the UI
    lets an operator benchmark any installed model under any role, not
    just the ten defaults."""
    return InferenceProfile(
        model=model, role=role,
        num_ctx=num_ctx if num_ctx is not None else _num_ctx_for(model),
        temperature=temperature, top_p=top_p, seed=0,
        think=think if think is not None else (role in _THINKING_ROLES),
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        reasoning_budget_tokens=reasoning_budget_tokens,
    )


#: Roles whose model is a tool, not a conversational generalist: scoring
#: an embedding or a reranker on the generative task sets would produce a
#: number that measures nothing. A tag that serves one of these *and* a
#: generalist role stays selectable — only the specialist-only ones leave.
SPECIALIZED_ROLES = frozenset({"embedding", "reranker", "ocr"})
_SPECIALIZED_ARGS = frozenset({"--reranking", "--embedding", "--embeddings"})


def fleet_models() -> list[dict]:
    """Every catalog tag an operator may benchmark under any role.

    The launch form used to offer only DEFAULT_PROFILES — the models
    already assigned — so a newly catalogued model could only be tested
    by typing its tag by hand. Here the fleet is the llama.cpp catalog
    itself: add an entry to config/models.yaml and it appears, with no
    list to keep in sync. The GGUF is checked on disk, because
    `available` is only set when someone remembered to mark it absent.
    """
    from pathlib import Path

    from backend.core.config import get_settings, load_models_config

    config = load_models_config() or {}
    catalog = config.get("llamacpp") or {}
    assigned: dict[str, list[str]] = {}
    for role, spec in (config.get("roles") or {}).items():
        tag = (spec or {}).get("model")
        if tag:
            assigned.setdefault(tag, []).append(role)

    default_dir = get_settings().llamacpp_gguf_dir
    fleet = []
    for tag, entry in sorted(catalog.items()):
        entry = entry or {}
        if entry.get("available") is False or not entry.get("gguf"):
            continue
        if not (Path(entry.get("gguf_dir") or default_dir) / entry["gguf"]).exists():
            continue
        if _SPECIALIZED_ARGS & set(entry.get("extra_args") or []):
            continue
        roles = assigned.get(tag, [])
        if roles and set(roles) <= SPECIALIZED_ROLES:
            continue
        fleet.append({
            "model": tag, "roles": roles, "num_ctx": _num_ctx_for(tag),
            "vision": bool(entry.get("mmproj")),
        })
    return fleet
