"""Discovery of an installed Omarchy environment."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path


_DEFAULT_OMARCHY_PATH = Path("/usr/share/omarchy")
_DEFAULT_OMARCHY_CLI = Path("/usr/bin/omarchy")
_DEFAULT_OMARCHY_SHELL = Path("/usr/bin/omarchy-shell")
_ALLOWED_SYSTEM_CLI_DIRS = (Path("/usr/bin"), Path("/usr/local/bin"))
_OMARCHY_SKILL_NAME = "omarchy"

_RUNTIME_ENV_KEYS = frozenset({
    "HOME", "USER", "LOGNAME", "SHELL", "PATH", "PWD", "OLDPWD",
    "TERM", "COLORTERM", "LANG", "LC_ALL", "TMPDIR", "TMP", "TEMP", "TZ",
    "DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
    "XDG_SESSION_TYPE", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    "HERMES_HOME", "HERMES_OS_WORKSPACE", "HERMES_WRITE_SAFE_ROOT",
    "OLLAMA_HOST", "OLLAMA_MODELS", "HSA_OVERRIDE_GFX_VERSION",
    "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "PYTHONUNBUFFERED",
})
_RUNTIME_ENV_PREFIXES = ("LC_", "XDG_")


def restricted_runtime_environment(
    base: Mapping[str, str] | None = None,
    *,
    extra_keys: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build the minimal environment for a trusted Omarchy subprocess."""
    source = dict(os.environ if base is None else base)
    result = {
        key: value
        for key, value in source.items()
        if key in _RUNTIME_ENV_KEYS or key.startswith(_RUNTIME_ENV_PREFIXES)
    }
    # Tous les scripts `omarchy-*` lisent `$OMARCHY_PATH` (`omarchy-theme-list`
    # : `find "$OMARCHY_PATH/themes/"`). Filtré ici, `omarchy theme list`
    # sortait 0 avec une sortie vide — le panneau Thèmes était vide, sans
    # erreur (tour des vues, 2026-09-28). Repli sur le chemin d'installation
    # standard quand le processus ne l'a pas hérité (unité systemd).
    omarchy_path = source.get("OMARCHY_PATH")
    if not omarchy_path and _DEFAULT_OMARCHY_PATH.is_dir():
        omarchy_path = str(_DEFAULT_OMARCHY_PATH)
    if omarchy_path:
        result["OMARCHY_PATH"] = omarchy_path
    if extra_keys:
        result.update({key: str(value) for key, value in extra_keys.items()})
    return result


@dataclass(frozen=True)
class OmarchyEnvironment:
    """Resolved Omarchy runtime information for the current user."""

    detected: bool
    omarchy_path: Path | None
    hermes_home: Path
    skill_dir: Path
    skill_file: Path
    cli_path: Path | None
    config_roots: tuple[Path, ...]
    protected_roots: tuple[Path, ...]
    profile_skill_dirs: tuple[Path, ...]
    shell_path: Path | None = None

    @property
    def skill_candidates(self) -> tuple[tuple[str, Path], ...]:
        candidates: list[tuple[str, Path]] = []
        if self.skill_file.is_file():
            candidates.append(("global", self.skill_file))
        candidates.extend(
            (path.parent.parent.name, path / "SKILL.md")
            for path in self.profile_skill_dirs
            if (path / "SKILL.md").is_file()
        )
        return tuple(candidates)

    @property
    def selected_skill_file(self) -> Path | None:
        candidates = self.skill_candidates
        return candidates[0][1] if candidates else None

    @property
    def selected_skill_source(self) -> str | None:
        candidates = self.skill_candidates
        return candidates[0][0] if candidates else None

    @property
    def skill_available(self) -> bool:
        return self.selected_skill_file is not None

    @property
    def cli_available(self) -> bool:
        return self.cli_path is not None

    @property
    def shell_available(self) -> bool:
        return self.shell_path is not None

    @property
    def status(self) -> str:
        if not self.detected:
            return "not_installed"
        if not self.cli_available or not self.skill_available:
            return "degraded"
        return "ready"

    @property
    def ready(self) -> bool:
        return self.status == "ready"


def omarchy_user_config_roots(home: Path | None = None) -> tuple[Path, ...]:
    user_home = (home or Path.home()).expanduser()
    return (
        user_home / ".config" / "omarchy",
        user_home / ".config" / "hypr",
        user_home / ".config" / "alacritty",
        user_home / ".config" / "foot",
        user_home / ".config" / "kitty",
        user_home / ".config" / "ghostty",
    )


def _resolve_system_binary(
    name: str,
    default: Path,
    env: Mapping[str, str],
    lookup: Callable[[str], str | None],
    override_name: str,
) -> Path | None:
    configured = env.get(override_name)
    if configured:
        # This is an explicit host-level configuration knob, outside the
        # model-controlled agent environment. The user may point Hermes at a
        # development Omarchy build; the default PATH discovery below remains
        # restricted to trusted system binary directories.
        candidate = Path(configured).expanduser().resolve()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        return None

    candidate = default.expanduser().resolve()
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return candidate

    found = lookup(name)
    if not found:
        return None
    candidate = Path(found).expanduser().resolve()
    if not candidate.is_file() or not os.access(candidate, os.X_OK):
        return None
    for root in _ALLOWED_SYSTEM_CLI_DIRS:
        try:
            candidate.relative_to(root.resolve())
            return candidate
        except ValueError:
            continue
    return None


def _resolve_omarchy_cli(
    env: Mapping[str, str], lookup: Callable[[str], str | None], default: Path,
) -> Path | None:
    return _resolve_system_binary("omarchy", default, env, lookup, "OMARCHY_CLI")


def _resolve_omarchy_shell(
    env: Mapping[str, str], lookup: Callable[[str], str | None], default: Path,
) -> Path | None:
    return _resolve_system_binary("omarchy-shell", default, env, lookup, "OMARCHY_SHELL_CLI")


def detect_omarchy(
    *,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
    command_lookup: Callable[[str], str | None] | None = None,
    omarchy_default: Path | None = None,
    cli_default: Path | None = None,
    shell_default: Path | None = None,
) -> OmarchyEnvironment:
    """Discover Omarchy without executing commands or modifying the system.

    ``omarchy_default``/``cli_default``/``shell_default`` are injectable so
    tests can simulate "not installed" deterministically — production
    callers never pass them, so real discovery still checks the real
    packaged paths (``/usr/share/omarchy``, ``/usr/bin/omarchy``,
    ``/usr/bin/omarchy-shell``). Left as ``None`` and resolved against the
    module-level constants inside the function body (rather than bound as
    literal default values) so `monkeypatch.setattr(environment_module,
    "_DEFAULT_OMARCHY_CLI", ...)` keeps working too — a default value bound
    at def-time wouldn't see that patch.
    """
    omarchy_default = omarchy_default if omarchy_default is not None else _DEFAULT_OMARCHY_PATH
    cli_default = cli_default if cli_default is not None else _DEFAULT_OMARCHY_CLI
    shell_default = shell_default if shell_default is not None else _DEFAULT_OMARCHY_SHELL
    env = environ if environ is not None else os.environ
    user_home = (home or Path.home()).expanduser()
    hermes_home_value = env.get("HERMES_HOME")
    hermes_home = Path(hermes_home_value).expanduser() if hermes_home_value else user_home / ".hermes"

    omarchy_value = env.get("OMARCHY_PATH")
    explicit_omarchy_path = omarchy_value is not None and bool(omarchy_value.strip())
    configured_path = None
    if explicit_omarchy_path:
        candidate = Path(omarchy_value).expanduser().resolve()
        configured_path = candidate if candidate.is_dir() else None
    packaged_path = None if explicit_omarchy_path else (omarchy_default if omarchy_default.is_dir() else None)
    omarchy_path = configured_path or packaged_path

    lookup = command_lookup or shutil.which
    cli_path = _resolve_omarchy_cli(env, lookup, cli_default)
    shell_path = _resolve_omarchy_shell(env, lookup, shell_default)

    skill_dir = hermes_home / "skills" / _OMARCHY_SKILL_NAME
    skill_file = skill_dir / "SKILL.md"
    profiles_root = hermes_home / "profiles"
    profile_skill_dirs = tuple(sorted(profiles_root.glob("*/skills/omarchy"))) if profiles_root.is_dir() else ()

    detected = omarchy_path is not None or cli_path is not None or shell_path is not None or any(
        (path / "SKILL.md").is_file() for path in (skill_dir, *profile_skill_dirs)
    )

    return OmarchyEnvironment(
        detected=detected,
        omarchy_path=omarchy_path,
        hermes_home=hermes_home,
        skill_dir=skill_dir,
        skill_file=skill_file,
        cli_path=cli_path,
        config_roots=omarchy_user_config_roots(user_home),
        protected_roots=(_DEFAULT_OMARCHY_PATH,),
        profile_skill_dirs=profile_skill_dirs,
        shell_path=shell_path,
    )


def skill_available_at(skill_dir: Path) -> bool:
    return (skill_dir / "SKILL.md").is_file()
