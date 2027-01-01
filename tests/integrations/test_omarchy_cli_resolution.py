from __future__ import annotations

import os
import stat
from pathlib import Path

import backend.integrations.omarchy.environment as environment_module
from backend.integrations.omarchy.environment import detect_omarchy


def test_explicit_omarchy_cli_override_is_supported(tmp_path: Path) -> None:
    cli = tmp_path / "omarchy"
    cli.write_text("#!/bin/sh\n", encoding="utf-8")
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)

    result = detect_omarchy(
        environ={"HOME": str(tmp_path / "home"), "OMARCHY_CLI": str(cli)},
        home=tmp_path / "home",
        command_lookup=lambda _: None,
    )

    assert result.cli_path == cli.resolve()
    assert result.cli_available is True


def test_arbitrary_user_path_binary_is_not_trusted(tmp_path: Path) -> None:
    fake_cli = tmp_path / "bin" / "omarchy"
    fake_cli.parent.mkdir(parents=True)
    fake_cli.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_cli.chmod(fake_cli.stat().st_mode | stat.S_IXUSR)

    # The real /usr/share/omarchy, /usr/bin/omarchy and /usr/bin/omarchy-shell
    # genuinely exist on the Omarchy target machine this test runs on, so
    # the packaged-path defaults have to be pointed at somewhere definitely
    # absent to actually exercise the lookup()-then-trust-boundary path
    # this test means to cover, instead of short-circuiting on the real
    # system binary before reaching it.
    missing = tmp_path / "no-omarchy-here"
    result = detect_omarchy(
        environ={"HOME": str(tmp_path / "home")},
        home=tmp_path / "home",
        command_lookup=lambda _: str(fake_cli),
        omarchy_default=missing / "share" / "omarchy",
        cli_default=missing / "bin" / "omarchy",
        shell_default=missing / "bin" / "omarchy-shell",
    )

    assert result.cli_path is None
    assert result.cli_available is False
    assert result.detected is False


def test_canonical_system_path_is_accepted_without_path_trust(tmp_path: Path, monkeypatch) -> None:
    system_cli = tmp_path / "usr" / "bin" / "omarchy"
    system_cli.parent.mkdir(parents=True)
    system_cli.write_text("#!/bin/sh\n", encoding="utf-8")
    system_cli.chmod(system_cli.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setattr(environment_module, "_DEFAULT_OMARCHY_CLI", system_cli)

    result = detect_omarchy(
        environ={"HOME": str(tmp_path / "home")},
        home=tmp_path / "home",
        command_lookup=lambda _: None,
    )

    assert result.cli_path == system_cli.resolve()
    assert result.cli_available is True
