"""Tests for the read-only Omarchy environment integration."""

from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.environment import (
    detect_omarchy,
    omarchy_user_config_roots,
)


def _which_nothing(command: str) -> str | None:
    return None


def _omarchy_installe(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """Une installation Omarchy fabriquée : `share/omarchy` et un exécutable
    `omarchy` dans un répertoire système de confiance.

    Ces tests lisaient le vrai `/usr/share/omarchy` et le vrai
    `/usr/bin/omarchy` de la machine Omarchy où ils ont été écrits : verts
    ici, rouges sur le runner Ubuntu de la CI (sonde du 2026-10-07). La
    découverte par PATH ne fait confiance qu'à `_ALLOWED_SYSTEM_CLI_DIRS` ;
    le répertoire fabriqué y est inscrit le temps du test.
    """
    from backend.integrations.omarchy import environment

    partage = tmp_path / "usr" / "share" / "omarchy"
    partage.mkdir(parents=True)
    binaires = tmp_path / "usr" / "bin"
    binaires.mkdir(parents=True)
    cli = binaires / "omarchy"
    cli.write_text("#!/bin/sh\n", encoding="utf-8")
    cli.chmod(0o755)
    monkeypatch.setattr(environment, "_ALLOWED_SYSTEM_CLI_DIRS", (binaires,))
    return partage, cli


def _absent_defaults(tmp_path: Path) -> dict[str, Path]:
    """Fake, definitely-nonexistent packaged-path defaults.

    The real `/usr/share/omarchy`, `/usr/bin/omarchy` and
    `/usr/bin/omarchy-shell` are genuinely present on the Omarchy target
    machine these tests run on, so a "not installed"/"packaged path
    absent" scenario can't be simulated by relying on their ambient
    absence — it has to inject definitely-missing paths instead.
    """
    missing = tmp_path / "no-omarchy-here"
    return {
        "omarchy_default": missing / "share" / "omarchy",
        "cli_default": missing / "bin" / "omarchy",
        "shell_default": missing / "bin" / "omarchy-shell",
    }


def test_detects_omarchy_from_environment(tmp_path: Path, monkeypatch) -> None:
    partage, _ = _omarchy_installe(tmp_path, monkeypatch)
    home = tmp_path / "home"
    skill = home / ".hermes" / "skills" / "omarchy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: omarchy\n---\n", encoding="utf-8")

    env = {
        "HOME": str(home),
        "HERMES_HOME": str(home / ".hermes"),
        "OMARCHY_PATH": str(partage),
    }

    result = detect_omarchy(
        environ=env,
        home=home,
        command_lookup=_which_nothing,
        **_absent_defaults(tmp_path),
    )

    assert result.detected is True
    assert result.omarchy_path == partage.resolve()
    assert result.hermes_home == home / ".hermes"
    assert result.skill_dir == skill
    assert result.skill_available is True
    assert result.cli_available is False
    assert result.ready is False
    assert result.status == "degraded"


def test_detects_cli_without_assuming_packaged_path(tmp_path: Path, monkeypatch) -> None:
    _, cli = _omarchy_installe(tmp_path, monkeypatch)
    home = tmp_path / "home"
    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=lambda c: str(cli) if c == "omarchy" else None,
        **_absent_defaults(tmp_path),
    )

    assert result.detected is True
    assert result.cli_path == cli.resolve()
    assert result.cli_available is True
    assert result.skill_available is False
    assert result.status == "degraded"


def test_uses_default_hermes_home_when_unset(tmp_path: Path) -> None:
    home = tmp_path / "home"
    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
    )

    assert result.hermes_home == home / ".hermes"
    assert result.skill_dir == home / ".hermes" / "skills" / "omarchy"


def test_honors_custom_hermes_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    custom = tmp_path / "hermes-profile"
    result = detect_omarchy(
        environ={
            "HOME": str(home),
            "HERMES_HOME": str(custom),
        },
        home=home,
        command_lookup=_which_nothing,
    )

    assert result.hermes_home == custom
    assert result.skill_dir == custom / "skills" / "omarchy"


def test_discovers_profile_skill_directories(tmp_path: Path) -> None:
    home = tmp_path / "home"
    profile_a = home / ".hermes" / "profiles" / "work" / "skills" / "omarchy"
    profile_b = home / ".hermes" / "profiles" / "personal" / "skills" / "omarchy"
    profile_a.mkdir(parents=True)
    profile_b.mkdir(parents=True)

    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
    )

    assert result.profile_skill_dirs == tuple(sorted((profile_a, profile_b)))


def test_profile_skill_is_used_when_global_skill_is_missing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    profile = home / ".hermes" / "profiles" / "work" / "skills" / "omarchy"
    profile.mkdir(parents=True)
    profile_file = profile / "SKILL.md"
    profile_file.write_text("profile skill", encoding="utf-8")

    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
        **_absent_defaults(tmp_path),
    )

    assert result.skill_available is True
    assert result.selected_skill_file == profile_file
    assert result.selected_skill_source == "work"
    assert result.status == "degraded"


def test_global_skill_is_preferred_over_profile_skill(tmp_path: Path) -> None:
    home = tmp_path / "home"
    global_skill = home / ".hermes" / "skills" / "omarchy"
    profile = home / ".hermes" / "profiles" / "work" / "skills" / "omarchy"
    global_skill.mkdir(parents=True)
    profile.mkdir(parents=True)
    global_file = global_skill / "SKILL.md"
    profile_file = profile / "SKILL.md"
    global_file.write_text("global", encoding="utf-8")
    profile_file.write_text("profile", encoding="utf-8")

    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
    )

    assert result.selected_skill_file == global_file
    assert result.selected_skill_source == "global"


def test_user_config_roots_are_user_owned(tmp_path: Path) -> None:
    roots = omarchy_user_config_roots(tmp_path / "home")

    assert roots == (
        tmp_path / "home" / ".config" / "omarchy",
        tmp_path / "home" / ".config" / "hypr",
        tmp_path / "home" / ".config" / "alacritty",
        tmp_path / "home" / ".config" / "foot",
        tmp_path / "home" / ".config" / "kitty",
        tmp_path / "home" / ".config" / "ghostty",
    )


def test_ready_requires_omarchy_cli_and_skill(tmp_path: Path, monkeypatch) -> None:
    partage, cli = _omarchy_installe(tmp_path, monkeypatch)
    home = tmp_path / "home"
    skill = home / ".hermes" / "skills" / "omarchy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("skill", encoding="utf-8")

    result = detect_omarchy(
        environ={"HOME": str(home), "OMARCHY_PATH": str(partage)},
        home=home,
        command_lookup=lambda c: str(cli) if c == "omarchy" else None,
        **_absent_defaults(tmp_path),
    )

    assert result.ready is True
    assert result.status == "ready"


def test_not_installed_state(tmp_path: Path) -> None:
    home = tmp_path / "home"
    result = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
        **_absent_defaults(tmp_path),
    )

    assert result.detected is False
    assert result.status == "not_installed"
    assert result.ready is False
