"""Governed access to the Omarchy Shell IPC command surface."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Callable

from .command_executor import OmarchyCommandResult
from .environment import OmarchyEnvironment, restricted_runtime_environment


@dataclass(frozen=True)
class OmarchyShellOperation:
    """One explicitly supported Omarchy Shell IPC operation."""

    name: str
    args: tuple[str, ...]
    mutating: bool


OPERATIONS: dict[str, OmarchyShellOperation] = {
    "ping": OmarchyShellOperation("ping", ("ping",), False),
    "rescan_plugins": OmarchyShellOperation("rescan_plugins", ("shell", "rescanPlugins"), True),
    "reload_config": OmarchyShellOperation("reload_config", ("shell", "reloadConfig"), True),
    "apply_theme": OmarchyShellOperation("apply_theme", ("shell", "applyTheme"), True),
}

# Read-back operations are intentionally private. They are not another public
# control surface; they are deterministic postconditions for the mutations
# above, executed through the same trusted executable and restricted runtime
# environment. They are read-only and therefore do not alter user state.
_VERIFIERS: dict[str, tuple[str, ...]] = {
    "rescan_plugins": ("shell", "listPlugins"),
    "reload_config": ("shell", "listShellConfig"),
    "apply_theme": ("theme", "current"),
}


class OmarchyShellOperations:
    """Expose a small allowlisted Shell IPC API through Aegis."""

    def __init__(
        self,
        environment: OmarchyEnvironment,
        aegis: object,
        *,
        runner: Callable[..., object] | None = None,
    ) -> None:
        self._environment = environment
        self._aegis = aegis
        self._runner = runner

    @property
    def available(self) -> bool:
        return self._environment.shell_available

    def _run(self, shell: object, args: tuple[str, ...]) -> object:
        run = self._runner or subprocess.run
        return run(
            [str(shell), *args],
            cwd=str(shell.parent),
            env=restricted_runtime_environment(),
            text=True, encoding="utf-8", errors="replace",
            capture_output=True,
            check=False,
            shell=False,
            timeout=30.0,
        )

    def _verify(self, operation: str, shell: object) -> tuple[bool, str]:
        verifier = _VERIFIERS.get(operation)
        if verifier is None:
            return False, "No read-back verifier is defined for this mutation."
        try:
            completed = self._run(shell, verifier)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"Read-back verification failed: {exc}"
        code = getattr(completed, "returncode", None)
        stdout = str(getattr(completed, "stdout", "") or "").strip()
        if code != 0:
            return False, f"Read-back command exited with code {code}."
        if operation == "apply_theme" and not stdout:
            return False, "Read-back returned no active theme."
        return True, "Read-back command completed successfully."

    def execute(
        self,
        operation: str,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> OmarchyCommandResult:
        spec = OPERATIONS.get(operation)
        command = ("omarchy-shell", *(spec.args if spec else (operation,)))
        if spec is None:
            return OmarchyCommandResult(command=command, verdict="deny", exit_code=None, reason="Unsupported Omarchy Shell operation.")

        shell = self._environment.shell_path
        if shell is None:
            return OmarchyCommandResult(command=command, verdict="deny", exit_code=None, reason="Trusted Omarchy Shell executable is unavailable.")

        from backend.security.aegis_engine import ActionRequest, Verdict
        action = ActionRequest(
            # Tri du 2026-09-27 (config/security.yaml) : les opérations du
            # shell sont une liste fermée, chacune déjà marquée mutante ou
            # non — lecture d'état, ou préférence réversible relue après
            # coup. Aucune n'installe ni n'exécute de code tiers.
            action_type="desktop_preference" if spec.mutating else "desktop_read",
            description=f"Run Omarchy Shell IPC {operation}",
            target_path=str(shell),
            requesting_agent="omarchy-shell",
            task_id=task_id,
            project_id=project_id,
            discriminants=(("executable", str(shell)), ("argv", "\x1f".join(command))),
        )
        decision = self._aegis.evaluate(action)
        if decision.verdict is not Verdict.ALLOW:
            return OmarchyCommandResult(command=command, verdict=decision.verdict.value, exit_code=None, reason=decision.reason)

        try:
            completed = self._run(shell, spec.args)
        except subprocess.TimeoutExpired as exc:
            return OmarchyCommandResult(command=command, verdict=Verdict.ALLOW.value, exit_code=None, executed=True, reason=f"Omarchy Shell IPC timed out: {exc}")
        except OSError as exc:
            return OmarchyCommandResult(command=command, verdict=Verdict.ALLOW.value, exit_code=None, executed=False, reason=f"Could not execute Omarchy Shell IPC: {exc}")

        code = getattr(completed, "returncode", None)
        result = OmarchyCommandResult(
            command=command,
            verdict=Verdict.ALLOW.value,
            exit_code=code,
            stdout=getattr(completed, "stdout", "") or "",
            stderr=getattr(completed, "stderr", "") or "",
            executed=True,
            reason="Omarchy Shell IPC completed successfully." if code == 0 else f"Omarchy Shell IPC exited with code {code}.",
        )
        if code != 0 or not spec.mutating:
            return result

        verified, detail = self._verify(operation, shell)
        return OmarchyCommandResult(
            command=result.command,
            verdict=result.verdict,
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
            executed=result.executed,
            verified=verified,
            verification_detail=detail,
            reason=("Omarchy Shell mutation completed and was read-back verified." if verified else "Omarchy Shell mutation executed but read-back verification failed."),
        )

    def rescan_plugins(self, **context: str | None) -> OmarchyCommandResult:
        return self.execute("rescan_plugins", **context)

    def reload_config(self, **context: str | None) -> OmarchyCommandResult:
        return self.execute("reload_config", **context)

    def apply_theme(self, **context: str | None) -> OmarchyCommandResult:
        return self.execute("apply_theme", **context)
