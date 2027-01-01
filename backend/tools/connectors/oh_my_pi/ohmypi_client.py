"""Oh My Pi headless client wrapper (HOS-055B, made real 2026-09-18).

Wraps the real `@oh-my-pi/pi-coding-agent` CLI (bin name `omp`) for headless
operation within Hermes. Thread-safe.

Two defects fixed here, found by actually running the tool rather than
trusting its presence on PATH (R-006's own lesson, applied one level
further):

1. **Wrong package.** The bare `omp` package on the public npm registry is
   an unrelated, abandoned project (~400 bytes, `express`/`nodemon` deps,
   no relation to Oh My Pi) — `npx omp` was silently trying to run *that*.
   The real CLI is published as `@oh-my-pi/pi-coding-agent` by `can1357`
   (https://omp.sh), bin name `omp`.
2. **Wrong runtime.** That package's own bin script requires `bun`, not
   plain `node` — `npx` alone fails with `env: 'bun': No such file or
   directory` even once the right package resolves. `bun`'s install
   location (`~/.bun/bin`) is not reliably on a service's PATH, so it is
   injected explicitly into the subprocess environment rather than assumed
   inherited.

Verified real, end-to-end, on this machine: `omp -p "..." --model
qwen35-9b --tools=read --cwd <dir>` against local Ollama actually read a
file and answered correctly about its real contents — not a canned
response, not a simulated one.

## Kill switch (2026-09-19)

Disabled by default. A real omp invocation is a `bun` process that (via
`--auto-approve`) drives its own agentic loop against a live Ollama model —
`subprocess.run(..., timeout=...)` only ever waited on and killed that one
process, and measured on this machine, several outlived their own test run
by minutes, still pinning a model in Ollama and burning CPU for work no
operator asked for. Whether that's an orphaned grandchild `bun` forks
internally or something else needs isolating before this runs unsupervised
again. Until then `_candidate_located()` short-circuits to "not installed"
regardless of what's actually on PATH — the honest failure path this
module already had — rather than delete the integration itself. Set
`HERMES_OHMYPI_ENABLED=1` to opt back in once the lifecycle issue is fixed.

2026-09-30 (§9.3 Lot C item 12) : `omp` est désormais chef de son groupe
de processus, tué en entier au délai (`executer_groupe`). L'interrupteur
reste fermé : la cause de 2026-09-19 n'a jamais été isolée, et ce
correctif n'a pas été mesuré sur un vrai `omp` — un `bun` qui changerait
lui-même de session échapperait encore au groupe.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.security.sous_processus import environnement_minimal, executer_groupe

from .ohmypi_models import (
    OhMyPiAction,
    OhMyPiRequest,
    OhMyPiResponse,
    OhMyPiStatus,
)

#: See "Kill switch" above. Read once at import time, like every other
#: environment-gated constant in this codebase (e.g. `harnais.disponible`) —
#: a client instance's lifetime is one process, so this never needs to
#: change mid-run.
_ENABLED = os.environ.get("HERMES_OHMYPI_ENABLED", "").strip().lower() in (
    "1", "true", "yes", "on")

_REAL_PACKAGE = "@oh-my-pi/pi-coding-agent"


def _bun_bin_dir() -> Optional[str]:
    """`bun`'s default install location — not assumed to already be on
    PATH (a systemd --user service's PATH is not a login shell's)."""
    candidate = Path.home() / ".bun" / "bin"
    return str(candidate) if (candidate / "bun").exists() else None


def _default_model() -> str:
    """The project's own designated agentic-coding model
    (config/models.yaml `code_agentic`) — never a name guessed here, so
    this stays in sync with whatever the rest of Hermes routes coding
    tasks to."""
    try:
        from backend.core.config import load_models_config

        return load_models_config()["roles"]["code_agentic"]["model"]
    except Exception:
        return ""


class OhMyPiClientError(Exception):
    pass


class OhMyPiClient:
    """Headless wrapper for the real Oh My Pi CLI (`omp`, package
    `@oh-my-pi/pi-coding-agent`), driven fully locally via Ollama — no
    API key, no paid account, consistent with the rest of this project's
    "local by default" model policy."""

    def __init__(self, omp_path: Optional[str] = None) -> None:
        self._lock = threading.RLock()
        self._bun_dir = _bun_bin_dir()
        self._omp_path = omp_path or self._detect_installation()
        self._version: Optional[str] = None
        self._last_health_check_at: Optional[float] = None
        self._history: list[OhMyPiResponse] = []
        self._max_history = 500

    def _detect_installation(self) -> Optional[str]:
        # A global `omp` (installed via `curl -fsSL https://omp.sh/install
        # | sh`, Homebrew, etc.) is preferred when present — no npx/bun
        # indirection needed.
        path = shutil.which("omp")
        if path:
            return path
        # Otherwise: fetch the real scoped package on demand via npx.
        # Deliberately not also gating on bun's presence here (R-006 Phase
        # 6's own point, one level further): a runner being locatable is
        # necessary, not sufficient — a missing bun surfaces as a real,
        # honest subprocess failure at execute() time ("env: 'bun': No
        # such file or directory"), not a silently-downgraded detection
        # result. `_subprocess_env()` still injects bun's directory
        # whenever it *is* installed, so the common case just works.
        if shutil.which("npx"):
            return "npx"
        return None

    def _candidate_located(self) -> bool:
        if not _ENABLED:
            return False
        with self._lock:
            if self._omp_path is None:
                self._omp_path = self._detect_installation()
            return self._omp_path is not None

    def is_installed(self) -> bool:
        """True only once a real invocation has actually succeeded — see
        a real invocation, not a candidate runner on PATH (R-006 Phase 6)."""
        return self.get_version() is not None

    def _subprocess_env(self) -> dict[str, str]:
        """A minimal environment (§9.3 Lot C item 12), with bun's directory
        on PATH even when the parent process's own PATH doesn't carry it
        (a systemd --user unit, a bare uvicorn invocation outside a login
        shell) — the exact gap that made the first real test of this
        integration fail with `env: 'bun': No such file or directory'`
        despite bun being genuinely installed."""
        # §9.3 Lot C, item 12 : omp est un agent de code — liste blanche,
        # pas l'environnement du backend. Une clé de fournisseur qu'il
        # devrait lire dans l'environnement se nomme dans
        # `HERMES_AGENT_ENV_ALLOWLIST`.
        env = environnement_minimal()
        if self._bun_dir is not None:
            env["PATH"] = f"{self._bun_dir}{os.pathsep}{env.get('PATH', '')}"
        return env

    def _omp_invocation(self) -> list[str]:
        if self._omp_path == "npx":
            return ["npx", "--yes", _REAL_PACKAGE]
        return [self._omp_path or "omp"]

    def execute(self, request: OhMyPiRequest) -> OhMyPiResponse:
        start = time.monotonic()
        response = OhMyPiResponse(request_id=request.id)

        with self._lock:
            if not self._candidate_located():
                response.status = OhMyPiStatus.ERROR
                response.error = (
                    "Oh My Pi (omp) is not installed" if _ENABLED
                    else "Oh My Pi désactivé (HERMES_OHMYPI_ENABLED absent)")
                response.duration_ms = (time.monotonic() - start) * 1000
                self._record(response, request)
                return response

            try:
                cmd = self._build_command(request)
                # Groupe tué en entier au délai (§9.3 Lot C item 12) :
                # `subprocess.run` ne tuait que `omp`, pas les `bun` qu'il
                # lance. `executer_groupe` est le point que les tests
                # remplacent pour ne jamais lancer le vrai `omp`.
                proc = executer_groupe(
                    cmd, capture_output=True, text=True,
                    timeout=request.timeout_seconds,
                    env=self._subprocess_env(),
                )
                response.duration_ms = (time.monotonic() - start) * 1000
                if proc.returncode == 0:
                    response.data = self._parse_output(request.action, proc.stdout)
                    response.status = OhMyPiStatus.SUCCESS
                else:
                    response.status = OhMyPiStatus.FAILED
                    response.error = proc.stderr.strip() or f"Exit {proc.returncode}"
            except subprocess.TimeoutExpired:
                response.status = OhMyPiStatus.TIMEOUT
                response.error = f"Timeout after {request.timeout_seconds}s"
                response.duration_ms = request.timeout_seconds * 1000
            except FileNotFoundError:
                response.status = OhMyPiStatus.ERROR
                response.error = f"omp not found at '{self._omp_path}'"
                response.duration_ms = (time.monotonic() - start) * 1000
            except Exception as e:
                response.status = OhMyPiStatus.ERROR
                response.error = str(e)
                response.duration_ms = (time.monotonic() - start) * 1000

        response.timestamp = datetime.now(timezone.utc)
        self._record(response, request)
        return response

    def _build_command(self, request: OhMyPiRequest) -> list[str]:
        """`omp` has no per-capability subcommands (no `--lsp-edit`,
        `--debug`, `--search` — those never existed on the real CLI, see
        module docstring). It is one agentic entry point: `-p <prompt>`
        plus a `--tools` scope. Each OhMyPiAction becomes a concrete
        instruction and the narrowest tool scope that can honestly
        satisfy it — read-only for navigation/search/diagnosis, +edit
        only for the two actions that are actually asked to change a
        file, +bash only for the two that are asked to run code.
        """
        base = self._omp_invocation()
        params = request.parameters
        action = request.action
        model = _default_model()
        common = ["--model", model] if model else []
        common += ["--mode", "text", "--no-pty", "--no-session", "--auto-approve"]

        def run(prompt: str, tools: str, cwd: Optional[str] = None) -> list[str]:
            cmd = base + ["-p", prompt, "--tools", tools] + common
            if cwd:
                cmd += ["--cwd", cwd]
            return cmd

        if action == OhMyPiAction.LSP_OPEN_FILE:
            f = params.get("file", "")
            return run(f"Read {f} and summarize its structure: top-level symbols, imports, and what it does.", "read")
        elif action == OhMyPiAction.LSP_EDIT:
            f = params.get("file", "")
            edit = params.get("edit", "")
            return run(f"In {f}, make exactly this change: {edit}. Edit the file directly; do not ask for confirmation.", "read,edit")
        elif action == OhMyPiAction.AST_TRANSFORM:
            f = params.get("file", "")
            transform = params.get("transform", "")
            return run(f"In {f}, apply this structural transformation: {transform}. Edit the file directly.", "read,edit")
        elif action == OhMyPiAction.DEBUG_START:
            program = params.get("program", "")
            return run(f"Investigate and diagnose the following, reading whatever files are relevant: {program}. Report the root cause, not a guess.", "read,bash")
        elif action == OhMyPiAction.DEBUG_STEP:
            return run("Continue the previous diagnosis with any additional detail you can now gather.", "read,bash")
        elif action == OhMyPiAction.EXECUTE_PYTHON:
            code = params.get("code", "")
            return run(f"Run this Python code exactly as given and report stdout/stderr/exit code, nothing else:\n{code}", "bash")
        elif action == OhMyPiAction.EXECUTE_JAVASCRIPT:
            code = params.get("code", "")
            return run(f"Run this JavaScript code (node) exactly as given and report stdout/stderr/exit code, nothing else:\n{code}", "bash")
        elif action == OhMyPiAction.GIT_OPERATION:
            op = params.get("op", "status")
            return run(f"Run `git {op}` in the current directory and report its real output verbatim.", "bash")
        elif action == OhMyPiAction.CODE_SEARCH:
            query = params.get("query", "")
            return run(f"Search the codebase for: {query}. List each real match as file:line with one line of context.", "read")
        elif action == OhMyPiAction.HEALTH_CHECK:
            return base + ["--version"]
        else:
            return run(str(action), "read")

    def _parse_output(self, action: str, stdout: str) -> Any:
        stripped = stdout.strip()
        if action == OhMyPiAction.HEALTH_CHECK:
            # `omp --version` prints e.g. "omp/18.2.5" — keep the raw
            # string as the version; it's a real detected value, not a
            # display label.
            self._version = stripped
            return {"version": stripped, "installed": True}
        return {"result": stripped, "action": action}

    def health_check(self) -> OhMyPiResponse:
        return self.execute(OhMyPiRequest(action=OhMyPiAction.HEALTH_CHECK, timeout_seconds=10.0))

    # Without a cooldown, is_installed() calling this on every check would
    # re-run a real subprocess on every single poll — R-006 Phase 6's
    # observed "runs climbing every 15s" symptom.
    _HEALTH_CHECK_COOLDOWN_S = 30.0

    def get_version(self) -> Optional[str]:
        with self._lock:
            now = time.monotonic()
            stale = (
                self._last_health_check_at is None
                or (now - self._last_health_check_at) >= self._HEALTH_CHECK_COOLDOWN_S
            )
            if self._version is None and stale:
                self._last_health_check_at = now
                resp = self.health_check()
                if resp.status == OhMyPiStatus.SUCCESS and isinstance(resp.data, dict):
                    self._version = resp.data.get("version", "")
            return self._version

    def _record(self, response: OhMyPiResponse, request: Optional[OhMyPiRequest] = None) -> None:
        # Une sonde de santé n'est pas une exécution. Comptées, les sondes
        # du coupe-circuit faisaient afficher « 5 exécutions · succès 0 % »
        # dans la vue Code pour un outil qui n'avait jamais rien exécuté
        # (tour des vues, 2026-09-28).
        if request is not None and request.action == OhMyPiAction.HEALTH_CHECK:
            return
        self._history.append(response)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history:]

    def get_history(self, limit: int = 50) -> list[OhMyPiResponse]:
        return list(self._history[-limit:])

    def stats(self) -> dict:
        total = len(self._history)
        if total == 0:
            return {"total_executions": 0, "success_rate": 0.0, "installed": self.is_installed(),
                    "version": self._version, "enabled": _ENABLED}
        success = sum(1 for r in self._history if r.status == OhMyPiStatus.SUCCESS)
        return {
            "total_executions": total, "success_count": success,
            "failure_count": sum(1 for r in self._history if r.status == OhMyPiStatus.FAILED),
            "timeout_count": sum(1 for r in self._history if r.status == OhMyPiStatus.TIMEOUT),
            "success_rate": round(success / total, 4),
            "avg_duration_ms": round(sum(r.duration_ms for r in self._history) / max(total, 1), 2),
            "installed": self.is_installed(), "version": self._version,
            "enabled": _ENABLED,
        }
