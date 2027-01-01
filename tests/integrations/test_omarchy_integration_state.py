from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.command_executor import OmarchyCommandExecutor
from backend.integrations.omarchy.environment import OmarchyEnvironment
from backend.integrations.omarchy.integration import OmarchyIntegration
from backend.integrations.omarchy.shell import OmarchyShellOperations
from backend.integrations.omarchy.theme import OmarchyThemeOperations


def make_environment(
    *,
    detected: bool,
    cli: Path | None,
    skill: Path | None,
) -> OmarchyEnvironment:
    skill_dir = skill.parent if skill is not None else Path("/tmp/omarchy-skill")
    return OmarchyEnvironment(
        detected=detected,
        omarchy_path=Path("/usr/share/omarchy") if detected else None,
        hermes_home=Path("/home/test/.hermes"),
        skill_dir=skill_dir,
        skill_file=skill if skill is not None else skill_dir / "SKILL.md",
        cli_path=cli,
        config_roots=(),
        protected_roots=(Path("/usr/share/omarchy"),),
        profile_skill_dirs=(),
    )


class NoopAegis:
    pass


def _integration(environment: OmarchyEnvironment, *, skill_registered: bool) -> OmarchyIntegration:
    executor = OmarchyCommandExecutor(environment, NoopAegis())
    return OmarchyIntegration(
        environment=environment,
        command_executor=executor,
        theme=OmarchyThemeOperations(executor),
        shell=OmarchyShellOperations(environment, NoopAegis()),
        skill_registered=skill_registered,
    )


def test_not_installed_status() -> None:
    environment = make_environment(detected=False, cli=None, skill=None)
    integration = _integration(environment, skill_registered=False)

    assert integration.status == "not_installed"
    assert integration.status_detail == "Omarchy was not detected."
    assert integration.ready is False


def test_degraded_status_when_only_cli_is_present() -> None:
    environment = make_environment(
        detected=True,
        cli=Path("/usr/bin/omarchy"),
        skill=None,
    )
    integration = _integration(environment, skill_registered=False)

    assert integration.status == "degraded"
    assert integration.status_detail == "Omarchy CLI is available, but the Omarchy skill is unavailable."
    assert integration.ready is False


def test_ready_requires_registered_skill(tmp_path: Path) -> None:
    # skill_available checks the real filesystem (OmarchyEnvironment.
    # selected_skill_file calls .is_file()), so the file has to actually
    # exist — a bare Path pointing nowhere always reads as unavailable.
    skill = tmp_path / ".hermes" / "skills" / "omarchy" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("skill", encoding="utf-8")
    environment = make_environment(
        detected=True,
        cli=Path("/usr/bin/omarchy"),
        skill=skill,
    )
    without_registration = _integration(environment, skill_registered=False)
    registered = _integration(environment, skill_registered=True)

    assert without_registration.status == "degraded"
    assert without_registration.status_detail == "Omarchy skill was discovered but could not be registered."
    assert registered.status == "ready"
    assert registered.status_detail == "Omarchy CLI and an installed skill are available."
