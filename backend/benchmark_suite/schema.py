"""Data shapes for the Hermes Benchmark Suite.

Everything downstream (registry, validators, scoring, store, runner) reads
and writes these — a task is data (loaded from YAML), never Python control
flow, so a new task or role never touches the engine.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

#: Bumped whenever scoring, validators, or the task schema itself change in
#: a way that makes an old run not directly comparable to a new one — see
#: store.py's compare(), which warns rather than silently comparing across
#: versions.
#: 1.1.0 (2026-09-25): max_tokens/reasoning_effort/reasoning_budget_tokens
#: now actually reach the runtime (they never did before — see CHANGELOG);
#: RunSummary gained sustained_frontier/peak_frontier/operational_pct
#: alongside the old frontier/global_pct fields (kept, not replaced); a
#: validator exception now yields TaskOutcome.VALIDATOR_ERROR instead of
#: being folded into RUNTIME_ERROR. Old runs remain readable — only their
#: new-field values are absent, not wrong.
BENCHMARK_VERSION = "1.1.0"


class Role(str, Enum):
    MICRO = "micro"
    TURBO = "turbo"
    STANDARD = "standard"
    ORCHESTRATOR = "orchestrator"
    CODE = "code"
    REASONING = "reasoning"
    VISION = "vision"


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXPERT = "expert"


#: Which battery step (S1..S8) belongs to which difficulty band — the
#: mission's own "S1-S2 facile, S3-S4 moyen, S5-S6 difficile, S7-S8
#: expert" progression, named once so nothing else hardcodes it.
STEP_DIFFICULTY: dict[int, Difficulty] = {
    1: Difficulty.EASY, 2: Difficulty.EASY,
    3: Difficulty.MEDIUM, 4: Difficulty.MEDIUM,
    5: Difficulty.HARD, 6: Difficulty.HARD,
    7: Difficulty.EXPERT, 8: Difficulty.EXPERT,
}

STEPS_PER_BATTERY = 8
TASKS_PER_STEP = 4
TOTAL_TASKS_PER_ROLE = STEPS_PER_BATTERY * TASKS_PER_STEP

#: A run passing 60% of a step's tasks is the mission's own definition of
#: "the model still holds at this step" — frontier is the last step to
#: clear it.
FRONTIER_THRESHOLD = 0.6
#: A task counts as "passed" (for frontier/pass-rate purposes, distinct
#: from its raw partial-credit score) at or above this score.
PASS_SCORE = 0.999


class Mode(str, Enum):
    QUICK = "quick"
    FULL = "full"


@dataclass(frozen=True)
class TaskSpec:
    """One task, exactly as its YAML entry describes it — the registry's
    output, the validator's input, never mutated after loading."""

    id: str
    role: Role
    step: int
    title: str
    category: str
    quick: bool
    validator: str
    validator_args: dict[str, Any] = field(default_factory=dict)
    prompt: Optional[str] = None
    messages: Optional[list[dict[str, Any]]] = None
    tools: Optional[list[str]] = None
    world: Optional[dict[str, Any]] = None
    image: Optional[dict[str, Any]] = None
    expected: Any = None
    timeout_s: float = 120.0
    #: None means "not overridden by this task" — falls back to the
    #: profile's own max_tokens (see runner.py). Bug found while wiring
    #: max_tokens through for real (2026-09-25): this used to default to
    #: 1024 unconditionally, so a profile's higher budget (2048/4096 for
    #: STANDARD/CODE/etc.) silently never took effect for any of the 5
    #: roles that don't set max_tokens per-task in their YAML — harmless
    #: only because nothing was ever sent to the server at all until now.
    max_tokens: Optional[int] = None
    think: Optional[bool] = None

    @property
    def difficulty(self) -> Difficulty:
        return STEP_DIFFICULTY[self.step]


@dataclass(frozen=True)
class InferenceProfile:
    """How to call a model for a benchmark run — temperature 0 / a fixed
    seed where the backend honours one, so two runs of the same config are
    the same experiment, not two different ones that happened to average
    out close."""

    model: str
    role: Role
    num_ctx: int
    #: Bug found while wiring a non-zero value through for real
    #: (2026-09-26, Bonsai2 integration): this field existed since the
    #: suite's first version but runner.py hardcoded 0.0 at every call
    #: site instead of reading it — harmless only because every profile
    #: that existed until now also used 0.0. A model whose own card
    #: mandates non-greedy sampling (e.g. a ternary/BitNet architecture
    #: where argmax decoding can degenerate) needs this to actually reach
    #: the wire.
    temperature: float = 0.0
    #: Same bug, same fix, same reason: not read anywhere until now.
    #: None omits the field (backend's own default).
    top_p: Optional[float] = None
    seed: int = 0
    think: Optional[bool] = None
    max_tokens: int = 1024
    #: 'default' keeps the chat template's own default (for Qwen3.8's
    #: template, that is documented as 'xhigh' when think=True and no
    #: effort is given — see docs/MODELES.md); 'minimal'..'max' are
    #: the levels llama-server forwards to the template unchanged. None
    #: omits the field entirely, which is NOT the same as 'default': it
    #: means "let the server's own --reasoning-effort default decide"
    #: rather than "keep the template's default" — the two usually
    #: coincide but aren't guaranteed to.
    reasoning_effort: Optional[str] = None
    #: Token budget for thinking. None omits the field (server default,
    #: -1/unrestricted unless the server was started with --reasoning-budget).
    #: -1 means unrestricted explicitly; 0 means no thinking; N>0 caps it.
    #: Deliberately not defaulted to a chosen value here — see CLAUDE.md's
    #: instruction not to pick one until the A/B measures the difference.
    reasoning_budget_tokens: Optional[int] = None


@dataclass
class TelemetrySample:
    """One measured call — see telemetry.py for how this is produced."""

    load_s: Optional[float] = None
    warmup_s: Optional[float] = None
    ttft_s: Optional[float] = None
    duration_s: float = 0.0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    prompt_tokens_per_s: Optional[float] = None
    generation_tokens_per_s: Optional[float] = None
    vram_peak_mb: Optional[int] = None
    ram_peak_mb: Optional[int] = None
    gpu_util_pct: Optional[float] = None
    finish_reason: Optional[str] = None
    provider: Optional[str] = None
    #: What was actually placed on the wire for this call — not the
    #: profile's static config, which a task-level override could in
    #: principle differ from (none does today, but the field should never
    #: silently answer "what was configured" when the question is "what
    #: was sent").
    max_tokens_requested: Optional[int] = None
    reasoning_effort_requested: Optional[str] = None
    reasoning_budget_requested: Optional[int] = None
    #: True/False only when reasoning_budget_requested was a finite N>0 and
    #: llama-server's own reasoning_budget_message marker was detected in
    #: the reasoning trace — a real signal, not inferred from duration or
    #: token count. None when no finite budget was requested (the question
    #: doesn't apply) or the backend gave no reasoning trace to check.
    reasoning_budget_exhausted: Optional[bool] = None
    #: Character length of the reasoning/thinking trace actually received.
    #: NOT a token count: llama.cpp's usage/timings report a single
    #: completion_tokens figure covering reasoning+content together, with
    #: no separate reasoning_tokens field (checked directly against the
    #: server source — OpenAI's completion_tokens_details.reasoning_tokens
    #: has no equivalent here). Reported as characters, honestly, rather
    #: than a fabricated token estimate — see CLAUDE.md on telemetry that's
    #: "absente plutôt que devinée".
    reasoning_chars: Optional[int] = None
    #: Énergie de la puce GPU (PPT `amdgpu`, pas la prise murale) — voir
    #: energie.py. `None` sans capteur, jamais zéro.
    power_avg_w: Optional[float] = None
    power_idle_w: Optional[float] = None
    energy_j: Optional[float] = None
    energy_prefill_j: Optional[float] = None
    energy_decode_j: Optional[float] = None
    #: Marginal : énergie de décodage au-dessus du repos, par jeton de
    #: sortie. `energy_*` restent bruts.
    joules_per_output_token: Optional[float] = None
    #: False quand le prefill a duré moins que le retard du capteur : la
    #: ventilation prefill/décodage n'est alors qu'indicative.
    prefill_fiable: Optional[bool] = None
    #: False sous une seconde de décodage : `joules_per_output_token` est
    #: alors `None` — le capteur ne résout pas une phase aussi courte.
    decode_fiable: Optional[bool] = None
    #: Utilisation de la bande passante mémoire (0..1) — voir efficacite.py.
    #: Posée par le runner, qui connaît le GGUF servi ; `None` sinon.
    mbu: Optional[float] = None


class TaskOutcome(str, Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    OOM = "oom"
    RUNTIME_ERROR = "runtime_error"
    INVALID_OUTPUT = "invalid_output"
    CANCELLED = "cancelled"
    #: The model/runtime answered fine — this task's own validator (or the
    #: registry's expected/args wiring for it) raised while scoring the
    #: answer. Distinct from RUNTIME_ERROR on purpose: a validator bug is a
    #: bug in this codebase, never evidence the model or the backend failed.
    VALIDATOR_ERROR = "validator_error"


@dataclass
class TaskResult:
    task: TaskSpec
    outcome: TaskOutcome
    score: float  # 0..1, partial credit where the validator supports it
    passed: bool
    detail: dict[str, Any] = field(default_factory=dict)
    input_snapshot: Any = None
    output_text: str = ""
    error: str = ""
    telemetry: TelemetrySample = field(default_factory=TelemetrySample)
    started_at: float = 0.0
    finished_at: float = 0.0


@dataclass
class RunConfig:
    run_id: str
    role: Role
    mode: Mode
    profile: InferenceProfile
    quantization: str = ""
    benchmark_version: str = BENCHMARK_VERSION
    task_set_hash: str = ""
    runtime: str = ""  # "llamacpp" | "ollama", resolved at run start
    request_source: str = "models_center"
    #: llama.cpp launch config actually used for this run (HOS-2026-09-26,
    #: mega-prompt §5e) — read from `LlamaCppProfile` the moment
    #: `_ensure_backend` resolves one, never guessed. `None` on every field
    #: when `runtime != "llamacpp"` (Ollama has no equivalent) or the
    #: backend never resolved (a run that failed before reaching that
    #: step). Without this, two runs of the same (model, role) with
    #: different KV cache types or GPU layer counts were indistinguishable
    #: in Evidence — a reproducibility gap, not a scoring one.
    gpu_layers: Optional[int] = None
    flash_attn: Optional[str] = None
    ctk: Optional[str] = None
    ctv: Optional[str] = None


@dataclass
class StepScore:
    step: int
    difficulty: Difficulty
    pass_rate: float
    mean_score: float
    task_count: int


@dataclass
class RunSummary:
    run_id: str
    easy_pct: float
    medium_pct: float
    hard_pct: float
    expert_pct: float
    global_pct: float
    quality_pct: float
    reliability_pct: float
    #: Kept for backward compatibility — identical to peak_frontier. New
    #: code should read sustained_frontier or peak_frontier explicitly
    #: rather than this ambiguous name.
    frontier: Optional[int]
    steps: list[StepScore] = field(default_factory=list)
    timeouts: int = 0
    oom: int = 0
    invalid_outputs: int = 0
    runtime_failures: int = 0
    #: A validator raising is never a model/runtime failure — counted
    #: separately from runtime_failures, and never folded into reliability_pct's
    #: failure count (a validator bug is this codebase's fault, not the run's).
    validator_errors: int = 0
    total_tasks: int = 0
    #: Last step (S1..S8) that is >=60% *and every step before it also is*
    #: — the conservative reading: the model held the line the whole way
    #: here, not just at this one step.
    sustained_frontier: Optional[int] = None
    #: Last step, anywhere in S1..S8, that was ever >=60% — what `frontier`
    #: computed all along (a non-monotonic curve can dip below threshold
    #: and recover; this is the old, permissive definition, kept exactly).
    peak_frontier: Optional[int] = None
    #: quality_pct x reliability_pct / 100 — "how good is it, weighted by
    #: how often it actually finishes" — distinct from global_pct (which
    #: already scores a failed task 0, so it's already an operational
    #: number; this is the same figure under its intended name, kept
    #: alongside global_pct rather than replacing it).
    operational_pct: float = 0.0


def canonical_hash(*parts: str) -> str:
    """sha256 over the given strings, joined — the task_set_hash and any
    other "does this content match what was run" fingerprint in this
    package all go through this one function so they hash consistently."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()
