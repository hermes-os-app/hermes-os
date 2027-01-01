"""Aegis-gated execution of the native ``omarchy`` CLI."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Sequence

from backend.security.aegis_engine import ActionRequest, Verdict

from .environment import OmarchyEnvironment, restricted_runtime_environment

OMARCHY_EXECUTABLE = "omarchy"

#: Un nom de thème acceptable pour une préférence auto-autorisée : lettres,
#: chiffres, espaces, tirets. Ni `/` ni `.` — `omarchy theme set` résout le
#: nom en dossier, et un nom qui remonte l'arborescence n'est plus une
#: préférence mais un chemin.
_NOM_DE_THEME = re.compile(r"^\w[\w\- ]{0,63}$")


def categorie_aegis(args: Sequence[str]) -> str:
    """La catégorie Aegis d'une commande `omarchy`, selon ce qu'elle fait
    (tri du 2026-09-27, voir `config/security.yaml`).

    Liste fermée : ce qui n'y figure pas reste un `system_command`, à
    validation obligatoire. Élargir la liste est un choix délibéré, jamais
    un effet de bord.
    """
    argv = tuple(str(a) for a in args)
    if argv in {("theme", "list"), ("theme", "current")}:
        return "desktop_read"
    if len(argv) == 3 and argv[:2] == ("theme", "set") and _NOM_DE_THEME.match(argv[2]):
        return "desktop_preference"
    return "system_command"


@dataclass(frozen=True)
class OmarchyCommandResult:
    """Outcome of one Omarchy CLI invocation."""

    command: tuple[str, ...]
    verdict: str
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0
    executed: bool = False
    verified: bool = False
    verification_detail: str = ""
    reason: str = ""


class OmarchyCommandExecutor:
    """Execute native Omarchy commands behind an injected Aegis evaluator."""

    def __init__(
        self,
        environment: OmarchyEnvironment,
        aegis: object,
        *,
        command_lookup: Callable[[str], str | None] | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self._environment = environment
        self._aegis = aegis
        self._command_lookup = command_lookup
        self._runner = runner or subprocess.run

    @property
    def aegis(self) -> object:
        """Expose the injected security evaluator through a read-only seam."""
        return self._aegis

    def execute(
        self,
        args: Sequence[str],
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        timeout_seconds: float = 120.0,
        verifier: Callable[[OmarchyCommandResult], tuple[bool, str]] | None = None,
    ) -> OmarchyCommandResult:
        """Authorize and optionally execute one native Omarchy command."""
        command = (OMARCHY_EXECUTABLE, *tuple(str(arg) for arg in args))
        display = " ".join(command)

        if not args:
            return OmarchyCommandResult(
                command=command,
                verdict=Verdict.DENY.value,
                exit_code=None,
                reason="An Omarchy subcommand is required.",
            )

        cli = self._environment.cli_path
        if cli is None:
            return OmarchyCommandResult(
                command=command,
                verdict=Verdict.DENY.value,
                exit_code=None,
                reason="Trusted Omarchy CLI path is unavailable.",
            )

        run_cwd = Path.home().resolve()
        action = ActionRequest(
            action_type=categorie_aegis(args),
            description=f"Run {display}",
            target_path=str(cli),
            requesting_agent="omarchy",
            task_id=task_id,
            project_id=project_id,
            discriminants=(
                ("executable", str(cli)),
                ("argv", "\x1f".join(command)),
                ("cwd", str(run_cwd)),
            ),
        )
        decision = self._aegis.evaluate(action)
        if decision.verdict is not Verdict.ALLOW:
            return OmarchyCommandResult(
                command=command,
                verdict=decision.verdict.value,
                exit_code=None,
                reason=decision.reason,
            )

        started = time.monotonic()
        try:
            completed = self._runner(
                [str(cli), *command[1:]],
                cwd=str(run_cwd),
                env=restricted_runtime_environment(),
                text=True,
                capture_output=True,
                check=False,
                shell=False,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            return OmarchyCommandResult(
                command=command,
                verdict=Verdict.ALLOW.value,
                exit_code=None,
                stdout=self._coerce_output(exc.stdout),
                stderr=self._coerce_output(exc.stderr),
                duration_ms=(time.monotonic() - started) * 1000,
                executed=True,
                reason=f"Command timed out after {timeout_seconds}s.",
            )
        except OSError as exc:
            return OmarchyCommandResult(
                command=command,
                verdict=Verdict.ALLOW.value,
                exit_code=None,
                duration_ms=(time.monotonic() - started) * 1000,
                executed=False,
                reason=f"Could not execute Omarchy CLI: {exc}",
            )

        result = OmarchyCommandResult(
            command=command,
            verdict=Verdict.ALLOW.value,
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration_ms=(time.monotonic() - started) * 1000,
            executed=True,
            reason=(
                "Omarchy command completed successfully."
                if completed.returncode == 0
                else f"Omarchy command exited with code {completed.returncode}."
            ),
        )

        if verifier is None:
            return result

        try:
            verified, detail = verifier(result)
        except Exception as exc:
            return replace(result, verification_detail=f"Verifier failed: {exc}")

        return replace(result, verified=bool(verified), verification_detail=detail)

    @staticmethod
    def _coerce_output(value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode(errors="replace")
        return str(value)
