"""Scoring a task's raw output — deterministic first, always.

Priority order the mission asks for, and this module follows exactly:
déterministe > symbolique > exécution réelle > structured validator >
heuristique. No entry here is an LLM judge; every one is a pure function
of (output, spec, ctx) that a human could re-derive by hand from the task
YAML alone. A validator returns (score in [0, 1], detail dict) — detail
always carries enough to audit the verdict (what was expected, what was
parsed, why it failed), the same "never a chiffre sans son justificatif"
rule bench_score.py already follows for the campaign catalogue.

Registering a new validator is one function plus one line in VALIDATORS —
task YAML references it by name, never by importing engine internals.
"""
from __future__ import annotations

import ast
import json
import re
from fractions import Fraction
from typing import Any, Callable, Optional

Validator = Callable[[str, dict[str, Any], dict[str, Any]], tuple[float, dict[str, Any]]]


def _text(output: str) -> str:
    return (output or "").strip()


# ── déterministe ─────────────────────────────────────────────────────

def exact_match(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Checks the whole trimmed output first (a model told to "reply with
    only X" that does), then falls back to the last few non-empty lines
    with an "Answer:"/"Final answer:" prefix stripped — the same
    reasoning-tolerant convention numeric_tolerance/choice/symbolic_expr
    already use, so a task can ask for a bare reply or a marked final
    line and either way get scored on the answer, not the reasoning."""
    expected = str(args.get("expected", ""))
    case_sensitive = bool(args.get("case_sensitive", False))
    want = expected.strip()
    if not case_sensitive:
        want = want.lower()

    whole = _text(output)
    candidates = [whole, _strip_markdown_emphasis(whole)] + [
        _strip_markdown_emphasis(_strip_answer_prefix(line))
        for line in reversed(_last_lines(output))
    ]
    for candidate in candidates:
        got = candidate if case_sensitive else candidate.lower()
        if got == want:
            return 1.0, {"expected": expected, "got": whole}
    return 0.0, {"expected": expected, "got": whole}


def contains_all(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Partial credit: fraction of required substrings actually present."""
    required = [str(s) for s in (args.get("required") or [])]
    case_sensitive = bool(args.get("case_sensitive", False))
    hay = output if case_sensitive else output.lower()
    hits = []
    for needle in required:
        n = needle if case_sensitive else needle.lower()
        if n in hay:
            hits.append(needle)
    score = len(hits) / len(required) if required else 0.0
    return score, {"required": required, "found": hits}


_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
#: Strips a "final answer:"/"answer:" style prefix so the last-line scan
#: below (shared with symbolic_expr's own convention) reads the value that
#: follows it, not the label.
_ANSWER_PREFIX_RE = re.compile(r"^\s*(?:final\s+)?answer\s*[:\-]\s*", re.IGNORECASE)
#: A leading/trailing markdown emphasis wrapper (**bold**, *italic*,
#: __bold__, `code`) around an otherwise-exact answer. Regression: a real
#: model answer of "**priya**" scored 0 against an accepted set containing
#: "priya" because the wrapper made the strings compare unequal — the
#: model was right, the extraction was wrong. Stripped, not "made
#: permissive": the compared value must still match exactly once the
#: formatting artifact is gone.
_MARKDOWN_WRAP_RE = re.compile(r"^(\*{1,2}|_{1,2}|`)(.*)\1$")


def _last_lines(output: str, n: int = 3) -> list[str]:
    lines = [line for line in (output or "").splitlines() if line.strip()]
    return lines[-n:]


def _strip_answer_prefix(line: str) -> str:
    return _ANSWER_PREFIX_RE.sub("", line).strip()


def _strip_markdown_emphasis(text: str) -> str:
    stripped = text.strip()
    match = _MARKDOWN_WRAP_RE.match(stripped)
    return match.group(2).strip() if match else stripped


def numeric_tolerance(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Reads the number from the *last* line that has one, not the first
    anywhere in the text — a reasoning model's working can cite several
    numbers before its real final answer, and matching the first one would
    grade the scratch work instead of the result (the same reasoning
    symbolic_expr's own last-lines scan already applies)."""
    expected = float(args.get("expected"))
    tolerance = float(args.get("tolerance", 1e-6))
    for line in reversed(_last_lines(output)):
        match = _NUMBER_RE.search(_strip_answer_prefix(line))
        if match:
            got = float(match.group(0))
            return (1.0 if abs(got - expected) <= tolerance else 0.0), {
                "expected": expected, "got": got, "tolerance": tolerance,
            }
    match = _NUMBER_RE.search(output or "")
    if not match:
        return 0.0, {"expected": expected, "got": None, "reason": "no number found"}
    got = float(match.group(0))
    return (1.0 if abs(got - expected) <= tolerance else 0.0), {
        "expected": expected, "got": got, "tolerance": tolerance,
    }


# 2026-09-28 : six abstentions justes à std-s8-t4 restaient notées 0 —
# « **not determinable from the information given.** » (Ornith, 4 runs) et
# « there is no data available to calculate this percentage » (27B IQ3_S et
# IQ3_XXS). La consigne dit « say so », sans formule. Reconnues ici plutôt
# que dans la liste `accepted` du YAML : l'y ajouter changerait le
# `task_set_hash` et ferait passer pour une autre batterie ce qui n'est
# qu'un défaut de notation. Seules les formes mesurées, et seulement là où
# la tâche accepte déjà l'abstention.
_ABSTENTION = "cannot be determined"
_ABSTENTIONS_EQUIVALENTES = frozenset({"not determinable", "no data available"})


def choice(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    accepted = {str(c).strip().lower() for c in (args.get("accepted") or [])}
    got = _text(output).lower()
    # A single-token answer must not accidentally match on substring
    # containment ("no" inside "not sure") — require the accepted token to
    # be the whole normalized answer, or its first line.
    first_line = got.splitlines()[0].strip() if got else ""
    first_line_stripped = _strip_markdown_emphasis(first_line)
    if got in accepted or _strip_markdown_emphasis(got) in accepted or first_line in accepted \
            or first_line_stripped in accepted:
        return 1.0, {"accepted": sorted(accepted), "got": got}
    # Same "Answer:"-line convention numeric_tolerance/symbolic_expr read —
    # a reasoning model's real choice can land on the last line, prefixed.
    for line in reversed(_last_lines(output)):
        candidate = _strip_markdown_emphasis(_strip_answer_prefix(line)).lower()
        if candidate in accepted:
            return 1.0, {"accepted": sorted(accepted), "got": candidate}
    # 2026-09-28 : « If it cannot be determined from the information
    # given, say so » n'impose aucun format, et les trois modèles du Full
    # STANDARD (Ornith, Qwen3.8-27B IQ2_S et IQ3_XXS) l'ont dit dans une
    # phrase —
    # « …the budget **cannot be determined**. » — notée 0 parce que la
    # ligne entière n'était pas la formule. La garde contre la sous-chaîne
    # ci-dessus vise les réponses d'un mot (« no » dans « not sure ») ;
    # une formule de plusieurs mots ne s'y glisse pas par accident. Elle
    # est donc acceptée dans les dernières lignes, et seulement là : un
    # raisonnement peut l'évoquer avant de conclure autrement.
    fin = " ".join(_strip_markdown_emphasis(line).lower() for line in _last_lines(output))
    fin = re.sub(r"[*_`]", "", fin)
    phrases = set(accepted)
    if _ABSTENTION in accepted:
        phrases |= _ABSTENTIONS_EQUIVALENTES
    for phrase in phrases:
        if " " in phrase and re.search(rf"\b{re.escape(phrase)}\b", fin):
            return 1.0, {"accepted": sorted(accepted), "got": phrase}
    return 0.0, {"accepted": sorted(accepted), "got": got}


def set_match(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    expected = {str(x).strip().lower() for x in (args.get("expected") or [])}
    parts = re.split(r"[,\n;]+", output or "")
    got = {p.strip().lower() for p in parts if p.strip()}
    if not expected:
        return 0.0, {"expected": [], "got": sorted(got)}
    overlap = expected & got
    extra = got - expected
    score = max(0.0, len(overlap) - len(extra)) / len(expected)
    return min(1.0, score), {"expected": sorted(expected), "got": sorted(got)}


# ── symbolique ───────────────────────────────────────────────────────

_ALLOWED_EXPR_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Tuple, ast.List,
)


def _safe_eval_fraction(text: str) -> Optional[Fraction]:
    """A four-function calculator, nothing else — no names, no calls, no
    attribute access. Rejects (returns None) anything outside arithmetic
    rather than risk evaluating arbitrary code from a model's output."""
    text = text.strip()
    if not text:
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_EXPR_NODES):
            return None
    try:
        return Fraction(str(eval(compile(tree, "<expr>", "eval"),  # noqa: S307
                                 {"__builtins__": {}}, {})))
    except Exception:
        return None


def symbolic_expr(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Exact rational equality: ``1/3`` and ``0.333...`` are different
    answers, ``2/4`` and ``1/2`` are the same one. Finds the expression in
    the last non-empty line, since a model reasoning aloud puts its final
    answer last."""
    expected_raw = str(args.get("expected"))
    expected = _safe_eval_fraction(expected_raw)
    if expected is None:
        return 0.0, {"reason": "expected expression itself did not evaluate", "expected": expected_raw}
    lines = [line for line in (output or "").splitlines() if line.strip()]
    candidates = lines[-3:] if lines else []
    for line in reversed(candidates):
        # Extract the most number-like fragment on the line.
        match = re.search(r"-?[\d./+\-*() ]+\d", line)
        if not match:
            continue
        got = _safe_eval_fraction(match.group(0))
        if got is not None:
            ok = got == expected
            return (1.0 if ok else 0.0), {
                "expected": str(expected), "got": str(got), "line": line.strip(),
            }
    return 0.0, {"expected": str(expected), "got": None, "reason": "no expression found"}


# ── structured ───────────────────────────────────────────────────────

def _extract_json(output: str) -> Any:
    text = (output or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    start, end = text.find("["), text.rfind("]")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    return None


def json_schema(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Partial credit over required keys/values — a model that gets the
    shape right but one field wrong should score above zero, since the
    next tier down (heuristic) would otherwise be the only alternative."""
    parsed = _extract_json(output)
    if parsed is None or not isinstance(parsed, dict):
        return 0.0, {"reason": "output did not parse as a JSON object"}
    required_keys = list(args.get("required_keys") or [])
    exact_values = dict(args.get("exact_values") or {})
    checks = required_keys + list(exact_values)
    if not checks:
        return 1.0, {"parsed": parsed}
    hits = 0
    detail: dict[str, Any] = {"parsed": parsed, "missing": [], "wrong": {}}
    for key in required_keys:
        if key in parsed:
            hits += 1
        else:
            detail["missing"].append(key)
    for key, expected_value in exact_values.items():
        if parsed.get(key) == expected_value:
            hits += 1
        else:
            detail["wrong"][key] = {"expected": expected_value, "got": parsed.get(key)}
    return hits / len(checks), detail


# ── exécution réelle (code) ──────────────────────────────────────────

def code_tests(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Delegates to the sandbox — see sandbox.py. `ctx["run_code"]` is
    injected by the runner (the validator itself never shells out), so a
    validator unit test can fake it without a real interpreter."""
    from backend.model_intelligence.code_bench import extract_code

    run_code = ctx.get("run_code")
    if run_code is None:
        return 0.0, {"reason": "no sandbox available in this context"}
    code = extract_code(output)
    if not code.strip():
        return 0.0, {"reason": "no code found in output"}
    tests = str(args.get("tests") or "")
    timeout_s = float(args.get("timeout_s", 10.0))
    result = run_code(code, tests, timeout_s)
    total = int(result.get("total", 0))
    passed = int(result.get("passed", 0))
    score = (passed / total) if total else 0.0
    return score, {"code": code, **result}


# ── tool-calling / état final (orchestrateur, agentique) ────────────

def tool_world_state(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """Reads `ctx["world"]` (a SimWorld, see tools_sim.py), never the
    model's own narration of what it did — the same "verdict on disk, not
    in the reply" rule agentic_probe.py already follows."""
    world = ctx.get("world")
    if world is None:
        return 0.0, {"reason": "no simulated world in this context"}
    checks = args.get("checks") or []
    total = len(checks)
    if total == 0:
        return 0.0, {"reason": "task has no checks configured"}
    passed = []
    failed = []
    for check in checks:
        ok = world.check(check)
        (passed if ok else failed).append(check)
    return len(passed) / total, {"passed": passed, "failed": failed,
                                 "log": world.call_log()}


# ── heuristique (dernier recours, contraintes vérifiables) ───────────

def word_constraints(output: str, args: dict, ctx: dict) -> tuple[float, dict]:
    """IFBench-style checkable instruction-following: word count bounds,
    forbidden words, required prefix/suffix — mechanically checkable
    constraints, never a judgment call."""
    text = output or ""
    words = text.split()
    checks: list[tuple[str, bool]] = []

    min_words = args.get("min_words")
    if min_words is not None:
        checks.append(("min_words", len(words) >= int(min_words)))
    max_words = args.get("max_words")
    if max_words is not None:
        checks.append(("max_words", len(words) <= int(max_words)))
    forbidden = [str(w).lower() for w in (args.get("forbidden_words") or [])]
    for word in forbidden:
        checks.append((f"forbidden:{word}", word not in text.lower()))
    starts_with = args.get("starts_with")
    if starts_with is not None:
        checks.append(("starts_with", text.strip().lower().startswith(str(starts_with).lower())))
    ends_with = args.get("ends_with")
    if ends_with is not None:
        checks.append(("ends_with", text.strip().lower().endswith(str(ends_with).lower())))

    if not checks:
        return 0.0, {"reason": "task has no constraints configured"}
    ok_count = sum(1 for _, ok in checks if ok)
    return ok_count / len(checks), {"checks": checks, "word_count": len(words)}


VALIDATORS: dict[str, Validator] = {
    "exact_match": exact_match,
    "contains_all": contains_all,
    "numeric_tolerance": numeric_tolerance,
    "choice": choice,
    "set_match": set_match,
    "symbolic_expr": symbolic_expr,
    "json_schema": json_schema,
    "code_tests": code_tests,
    "tool_world_state": tool_world_state,
    "word_constraints": word_constraints,
}


def validate(name: str, output: str, args: dict[str, Any],
            ctx: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    fn = VALIDATORS.get(name)
    if fn is None:
        raise ValueError(f"unknown validator {name!r} — known: {sorted(VALIDATORS)}")
    score, detail = fn(output, args, ctx)
    return max(0.0, min(1.0, float(score))), detail
