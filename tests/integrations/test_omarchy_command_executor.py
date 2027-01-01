from __future__ import annotations

import os
from pathlib import Path
from subprocess import CompletedProcess

from backend.integrations.omarchy.command_executor import OmarchyCommandExecutor, OmarchyCommandResult
from backend.integrations.omarchy.environment import OmarchyEnvironment
from backend.security.aegis_engine import Verdict


class FakeAegis:
    def __init__(self, verdict: Verdict = Verdict.ALLOW) -> None:
        self.verdict = verdict
        self.actions = []

    def evaluate(self, action):
        self.actions.append(action)
        from backend.security.aegis_engine import AegisDecision
        return AegisDecision(self.verdict, "fake decision", action.action_type)


def make_environment(tmp_path: Path) -> OmarchyEnvironment:
    skill_dir = tmp_path / ".hermes" / "skills" / "omarchy"
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text("# Omarchy\n", encoding="utf-8")
    cli = tmp_path / "omarchy"
    cli.write_text("", encoding="utf-8")
    return OmarchyEnvironment(
        detected=True,
        omarchy_path=tmp_path / "omarchy-root",
        hermes_home=tmp_path / ".hermes",
        skill_dir=skill_dir,
        skill_file=skill_file,
        cli_path=cli,
        config_roots=(tmp_path / ".config" / "omarchy",),
        protected_roots=(Path("/usr/share/omarchy"),),
        profile_skill_dirs=(),
    )


def test_empty_args_are_denied(tmp_path: Path) -> None:
    aegis = FakeAegis()
    executor = OmarchyCommandExecutor(make_environment(tmp_path), aegis, command_lookup=lambda _: None)
    result = executor.execute([])
    assert result.verdict == Verdict.DENY.value
    assert result.executed is False
    assert aegis.actions == []


def test_missing_cli_is_denied(tmp_path: Path) -> None:
    aegis = FakeAegis()
    environment = make_environment(tmp_path)
    environment = OmarchyEnvironment(**{**environment.__dict__, "cli_path": None})
    executor = OmarchyCommandExecutor(environment, aegis, command_lookup=lambda _: None)
    result = executor.execute(["version"])
    assert result.verdict == Verdict.DENY.value
    assert result.executed is False
    assert aegis.actions == []


def test_aegis_deny_blocks_execution(tmp_path: Path) -> None:
    aegis = FakeAegis(Verdict.REQUIRE_HUMAN_VALIDATION)
    called = False

    def runner(*args, **kwargs):
        nonlocal called
        called = True
        return CompletedProcess(args[0], 0, "ok", "")

    executor = OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    result = executor.execute(["theme", "set", "catppuccin"])
    assert result.verdict == Verdict.REQUIRE_HUMAN_VALIDATION.value
    assert result.executed is False
    assert called is False
    assert len(aegis.actions) == 1
    # Contract replaced 2026-09-27 (74b38c0): a theme change is a
    # reversible desktop preference, no longer a system_command. What this
    # test guards is unchanged — whatever the category, a non-ALLOW
    # verdict from Aegis means nothing runs.
    assert aegis.actions[0].action_type == "desktop_preference"
    assert aegis.actions[0].discriminants
    assert ("cwd", str(Path.home().resolve())) in aegis.actions[0].discriminants


def test_allowed_command_uses_argv_restricted_environment_and_no_shell(tmp_path: Path, monkeypatch) -> None:
    aegis = FakeAegis(Verdict.ALLOW)
    calls = []

    def runner(*args, **kwargs):
        calls.append((args, kwargs))
        return CompletedProcess(args[0], 0, "version output", "")

    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setenv("OMEGA_SECRET", "must-not-cross")
    monkeypatch.setenv("HOME", "/home/alice")
    environment = make_environment(tmp_path)
    executor = OmarchyCommandExecutor(environment, aegis, runner=runner)
    result = executor.execute(["version"])

    assert result.executed is True
    assert result.exit_code == 0
    assert result.stdout == "version output"
    assert result.verified is False
    # runner receives a single argv list (subprocess.run's own convention),
    # not unpacked positional args.
    assert calls[0][0] == ([str(environment.cli_path), "version"],)
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["cwd"] == str(Path.home().resolve())
    child_env = calls[0][1]["env"]
    assert child_env["PATH"] == "/usr/bin"
    assert child_env["HOME"] == "/home/alice"
    assert "OMEGA_SECRET" not in child_env
    assert child_env != os.environ


def test_verifier_can_prove_postcondition(tmp_path: Path) -> None:
    aegis = FakeAegis(Verdict.ALLOW)

    def runner(*args, **kwargs):
        return CompletedProcess(args[0], 0, "done", "")

    def verifier(result: OmarchyCommandResult) -> tuple[bool, str]:
        return result.exit_code == 0 and result.stdout == "done", "expected output observed"

    executor = OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    result = executor.execute(["version"], verifier=verifier)
    assert result.executed is True
    assert result.verified is True
    assert result.verification_detail == "expected output observed"


def test_execution_context_is_not_agent_controlled(tmp_path: Path) -> None:
    import inspect
    signature = inspect.signature(OmarchyCommandExecutor.execute)
    assert "cwd" not in signature.parameters
    assert "environment" not in signature.parameters


def test_default_cwd_is_home(tmp_path: Path) -> None:
    aegis = FakeAegis(Verdict.ALLOW)
    captured = {}

    def runner(*args, **kwargs):
        captured.update(kwargs)
        return CompletedProcess(args[0], 0, "", "")

    executor = OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    executor.execute(["commands"])
    assert captured["cwd"] == str(Path.home().resolve())
    assert captured["shell"] is False
