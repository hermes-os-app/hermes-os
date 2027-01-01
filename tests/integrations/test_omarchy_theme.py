from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess

from backend.integrations.omarchy.command_executor import OmarchyCommandExecutor
from backend.integrations.omarchy.environment import OmarchyEnvironment
from backend.integrations.omarchy.theme import OmarchyThemeOperations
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
    skill_file.write_text("skill", encoding="utf-8")
    cli = tmp_path / "omarchy"
    cli.write_text("", encoding="utf-8")
    return OmarchyEnvironment(
        detected=True,
        omarchy_path=tmp_path / "omarchy-root",
        hermes_home=tmp_path / ".hermes",
        skill_dir=skill_dir,
        skill_file=skill_file,
        cli_path=cli,
        config_roots=(),
        protected_roots=(Path("/usr/share/omarchy"),),
        profile_skill_dirs=(),
    )


def test_list_themes_uses_exact_typed_argv(tmp_path: Path) -> None:
    aegis = FakeAegis()
    calls = []

    def runner(*args, **kwargs):
        calls.append((args, kwargs))
        return CompletedProcess(args[0], 0, "theme-a\ntheme-b\n", "")

    operations = OmarchyThemeOperations(
        OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    )
    result = operations.list_themes()

    assert result.executed is True
    assert calls[0][0][0][0] == str(tmp_path / "omarchy")
    assert calls[0][0][0][1:] == ["theme", "list"]
    assert calls[0][1]["shell"] is False


def test_current_theme_is_a_governed_read(tmp_path: Path) -> None:
    aegis = FakeAegis()

    def runner(*args, **kwargs):
        return CompletedProcess(args[0], 0, "Current theme: catppuccin\n", "")

    operations = OmarchyThemeOperations(
        OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    )
    result = operations.current_theme()

    assert result.exit_code == 0
    assert result.stdout == "Current theme: catppuccin\n"
    assert len(aegis.actions) == 1
    assert ("argv", "\x1f".join(("omarchy", "theme", "current"))) in aegis.actions[0].discriminants


def test_set_theme_requires_successful_read_back(tmp_path: Path) -> None:
    aegis = FakeAegis()
    calls = []

    def runner(*args, **kwargs):
        calls.append(args[0])
        if args[0][1:4] == ["theme", "set", "catppuccin"]:
            return CompletedProcess(args[0], 0, "applied\n", "")
        return CompletedProcess(args[0], 0, "Current theme: catppuccin\n", "")

    operations = OmarchyThemeOperations(
        OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    )
    result = operations.set_theme(" catppuccin ")

    assert result.executed is True
    assert result.verified is True
    assert result.verification is not None
    assert result.verification.verification_detail == "Current theme is 'catppuccin'."
    assert calls == [
        [str(tmp_path / "omarchy"), "theme", "set", "catppuccin"],
        [str(tmp_path / "omarchy"), "theme", "current"],
    ]
    assert len(aegis.actions) == 2


def test_set_theme_does_not_claim_verified_when_read_back_differs(tmp_path: Path) -> None:
    aegis = FakeAegis()

    def runner(*args, **kwargs):
        if args[0][1:4] == ["theme", "set", "catppuccin"]:
            return CompletedProcess(args[0], 0, "applied\n", "")
        return CompletedProcess(args[0], 0, "Current theme: tokyo-night\n", "")

    operations = OmarchyThemeOperations(
        OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    )
    result = operations.set_theme("catppuccin")

    assert result.executed is True
    assert result.verified is False
    assert result.verification is not None
    assert "Expected 'catppuccin'" in result.verification.verification_detail


def test_set_theme_never_bypasses_aegis_for_verification(tmp_path: Path) -> None:
    aegis = FakeAegis(Verdict.REQUIRE_HUMAN_VALIDATION)
    called = False

    def runner(*args, **kwargs):
        nonlocal called
        called = True
        return CompletedProcess(args[0], 0, "applied\n", "")

    operations = OmarchyThemeOperations(
        OmarchyCommandExecutor(make_environment(tmp_path), aegis, runner=runner)
    )
    result = operations.set_theme("catppuccin")

    assert result.executed is False
    assert result.verified is False
    assert result.verification is None
    assert called is False
    assert len(aegis.actions) == 1
