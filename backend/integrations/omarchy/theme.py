"""Typed, Aegis-gated Omarchy theme operations.

The public API intentionally exposes semantic operations instead of asking
callers to manufacture raw argv lists. Mutations are followed by an explicit
read-back through the same Aegis-gated command boundary, so success is only
reported as verified when the resulting theme is observable.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .command_executor import OmarchyCommandExecutor, OmarchyCommandResult


@dataclass(frozen=True)
class OmarchyThemeResult:
    """Result of a typed Omarchy theme operation."""

    name: str | None
    command: OmarchyCommandResult
    verification: OmarchyCommandResult | None = None

    @property
    def executed(self) -> bool:
        return self.command.executed

    @property
    def verified(self) -> bool:
        return self.verification is not None and self.verification.verified

    @property
    def reason(self) -> str:
        if self.verification is not None and self.verification.verification_detail:
            return self.verification.verification_detail
        return self.command.reason


class OmarchyThemeOperations:
    """High-level theme operations backed by the native Omarchy CLI."""

    def __init__(self, executor: OmarchyCommandExecutor) -> None:
        self._executor = executor

    def list_themes(self, *, project_id: str | None = None, task_id: str | None = None) -> OmarchyCommandResult:
        return self._executor.execute(["theme", "list"], project_id=project_id, task_id=task_id)

    def current_theme(self, *, project_id: str | None = None, task_id: str | None = None) -> OmarchyCommandResult:
        return self._executor.execute(["theme", "current"], project_id=project_id, task_id=task_id)

    def set_theme(
        self,
        name: str,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> OmarchyThemeResult:
        """Apply a theme and verify the reported resulting state."""
        normalized = name.strip()
        if not normalized:
            denied = self._executor.execute([])
            return OmarchyThemeResult(name=None, command=denied)

        mutation = self._executor.execute(
            ["theme", "set", normalized],
            project_id=project_id,
            task_id=task_id,
        )
        if not mutation.executed or mutation.exit_code != 0:
            return OmarchyThemeResult(name=normalized, command=mutation)

        verification = self.current_theme(project_id=project_id, task_id=task_id)
        normalized_current = normalize_theme_output(verification.stdout)
        verified = (
            verification.executed
            and verification.exit_code == 0
            and normalized_current.casefold() == normalized.casefold()
        )
        verification = replace(
            verification,
            verified=verified,
            verification_detail=(
                f"Current theme is {normalized_current!r}."
                if verified
                else f"Expected {normalized!r}, observed {normalized_current!r}."
            ),
        )
        return OmarchyThemeResult(name=normalized, command=mutation, verification=verification)


def normalize_theme_output(output: str) -> str:
    """Normalize Omarchy's current-theme output to the comparable name."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        return ""
    value = lines[-1]
    for prefix in ("Current theme:", "current theme:", "Theme:", "theme:"):
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value