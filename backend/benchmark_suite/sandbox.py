"""Real, isolated execution for the CODE battery.

Not a security sandbox against a hostile third party — this project
chooses which models it benchmarks — but isolation against the ordinary
failure mode of model-written code: an infinite loop, a memory bomb, a
stray `os.remove`, or (mundane but real) a `requests.get()` a model adds
"to check something" that would otherwise reach the network from this
machine. `bwrap` (bubblewrap) gives a private mount and network namespace
with nothing bound but the interpreter and a scratch directory; `unshare
--net` is the fallback (no filesystem isolation, network only) when bwrap
isn't installed. Neither installed means an honest refusal — never a
silent, unsandboxed `subprocess.run`.

Verified by hand before this was written (see the test file): a network
call inside the sandbox raises OSError, a write outside the bound scratch
directory lands in an ephemeral namespace that vanishes with the process
(never the real host filesystem), and RLIMIT_AS via `preexec_fn` turns a
memory bomb into a clean MemoryError instead of pressuring the host.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from backend.security.sous_processus import environnement_minimal, executer_groupe

#: Bound into the sandbox read-only — enough for a stdlib-only Python
#: process to start and run. Tasks are stdlib-only by construction (no
#: third-party import in a CODE task's `code_tests` validator_args) so the
#: venv's own site-packages need not be exposed.
_RO_PATHS = ("/usr", "/lib", "/lib64")

_DEFAULT_MEMORY_LIMIT_BYTES = 512 * 1024 * 1024


class SandboxUnavailableError(RuntimeError):
    """Neither bwrap nor unshare is on this machine. Refuses rather than
    running model-written code unsandboxed — see the module docstring."""


def _python_executable() -> str:
    # sys.executable inside a venv is often a symlink into the system
    # interpreter (confirmed on this deployment) — resolved so the
    # sandbox binds a real, `/usr`-rooted path rather than a dangling
    # symlink target the mount namespace doesn't provide.
    return str(Path(sys.executable).resolve())


def _racines_en_lecture() -> list[str]:
    """`_RO_PATHS`, plus l'installation de l'interpréteur si elle vit ailleurs.

    Un Python hors de `/usr` — celui du runner CI sous
    `/opt/hostedtoolcache`, un Python géré par uv ou pyenv sous `~/.local`
    — était introuvable dans le bac à sable : `bwrap: execvp …: No such
    file or directory`, et chaque tâche CODE échouait avant sa première
    ligne (sonde CI du 2026-10-07, reproduit en 3.11 local). Seul son
    préfixe est monté, en lecture : ni le venv ni le dépôt n'y entrent.
    """
    racines = [p for p in _RO_PATHS if Path(p).exists()]
    for prefixe in {Path(sys.base_prefix).resolve(), Path(_python_executable()).parent.parent}:
        couvert = any(prefixe == Path(r) or Path(r) in prefixe.parents for r in racines)
        if not couvert and prefixe.exists():
            racines.append(str(prefixe))
    return racines


def _bwrap_command(script_path: Path, workdir: Path) -> list[str]:
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session"]
    for path in _racines_en_lecture():
        cmd += ["--ro-bind", path, path]
    cmd += [
        "--proc", "/proc", "--dev", "/dev",
        "--bind", str(workdir), str(workdir),
        "--chdir", str(workdir),
        "--setenv", "HOME", str(workdir),
        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        _python_executable(), str(script_path),
    ]
    return cmd


def _unshare_command(script_path: Path, workdir: Path) -> list[str]:
    # No filesystem isolation with this fallback — only network. Real,
    # but weaker than bwrap; callers should prefer bwrap and only reach
    # this when it isn't installed.
    return ["unshare", "--map-root-user", "--net", "--",
            _python_executable(), str(script_path)]


def _build_command(script_path: Path, workdir: Path) -> list[str]:
    if shutil.which("bwrap"):
        return _bwrap_command(script_path, workdir)
    if shutil.which("unshare"):
        return _unshare_command(script_path, workdir)
    raise SandboxUnavailableError(
        "neither bwrap nor unshare is installed on this machine — refusing "
        "to run model-written code unsandboxed"
    )


def _memory_limiter(limit_bytes: int):
    import resource  # absent de Windows, où ce bac à sable refuse de toute façon de tourner

    def _limit() -> None:
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
    return _limit


def run_isolated(
    script: str, *, timeout_s: float = 10.0,
    memory_limit_bytes: int = _DEFAULT_MEMORY_LIMIT_BYTES,
) -> dict[str, Any]:
    """Runs `script` as a standalone Python file, isolated. Returns
    ``{"returncode", "stdout", "stderr", "timed_out"}`` — never raises on
    the script's own failure (a non-zero exit or a traceback is data for
    the caller's validator to read), only on the sandbox itself being
    unavailable or failing to start.
    """
    with tempfile.TemporaryDirectory(prefix="hermes_bench_sandbox_") as tmp:
        workdir = Path(tmp)
        script_path = workdir / "task.py"
        script_path.write_text(script, encoding="utf-8")
        command = _build_command(script_path, workdir)

        try:
            # `bwrap` transmet l'environnement du parent tel quel : sans
            # `env`, le code du modèle lisait celui du backend. Groupe tué
            # au délai : le repli `unshare` n'a pas d'espace de PID à lui
            # (§9.3 Lot C item 12).
            completed = executer_groupe(
                command, capture_output=True, text=True, timeout=timeout_s,
                preexec_fn=_memory_limiter(memory_limit_bytes),
                env=environnement_minimal(),
            )
        except subprocess.TimeoutExpired as exc:
            return {
                "returncode": None, "timed_out": True,
                "stdout": exc.stdout or "", "stderr": exc.stderr or "",
            }
        return {
            "returncode": completed.returncode, "timed_out": False,
            "stdout": completed.stdout, "stderr": completed.stderr,
        }


def available() -> bool:
    return bool(shutil.which("bwrap") or shutil.which("unshare"))


_RESULT_MARKER = "###HERMES_BENCH_RESULT###"


def run_code_tests(code: str, tests: str, timeout_s: float = 10.0) -> dict[str, Any]:
    """Runs `code` then each non-blank line of `tests` as an independent
    assertion, isolated — the ``ctx["run_code"]`` the CODE battery's
    `code_tests` validator calls. One test raising doesn't stop the
    others: a model that gets 3 of 5 cases right should score 3/5, not 0.
    """
    import json

    test_lines = [line for line in tests.splitlines() if line.strip()]
    script = (
        code + "\n\n"
        "import json as _json\n"
        f"_test_lines = {test_lines!r}\n"
        "_results = {'total': len(_test_lines), 'passed': 0, 'errors': []}\n"
        "for _line in _test_lines:\n"
        "    try:\n"
        "        exec(_line, globals())\n"
        "        _results['passed'] += 1\n"
        "    except Exception as _exc:\n"
        "        _results['errors'].append("
        "{'test': _line, 'error': f'{type(_exc).__name__}: {_exc}'})\n"
        f"print({_RESULT_MARKER!r})\n"
        "print(_json.dumps(_results))\n"
    )

    outcome = run_isolated(script, timeout_s=timeout_s)
    if outcome["timed_out"]:
        return {"total": len(test_lines), "passed": 0,
               "errors": [{"test": "*", "error": "sandbox timed out"}]}
    stdout = outcome["stdout"] or ""
    if _RESULT_MARKER not in stdout:
        return {
            "total": len(test_lines), "passed": 0,
            "errors": [{"test": "*", "error": "code raised before tests ran: "
                       + (outcome["stderr"] or "").strip()[-500:]}],
        }
    payload = stdout.split(_RESULT_MARKER, 1)[1].strip()
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        return {"total": len(test_lines), "passed": 0,
               "errors": [{"test": "*", "error": "result payload was not valid JSON"}]}
