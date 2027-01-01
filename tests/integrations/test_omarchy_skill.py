"""Tests for exposing the external Omarchy skill to Hermes OS."""

from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.environment import detect_omarchy
from backend.integrations.omarchy.skill import (
    OMARCHY_SKILL_ID,
    build_omarchy_skill_descriptor,
    register_omarchy_skill,
)
from backend.skills.orchestrator import AdaptiveSkillOrchestrator


def _which_omarchy(command: str) -> str | None:
    return "/usr/bin/omarchy" if command == "omarchy" else None


def _which_nothing(command: str) -> str | None:
    return None


def test_build_descriptor_points_to_external_skill(tmp_path: Path) -> None:
    home = tmp_path / "home"
    skill = home / ".hermes" / "skills" / "omarchy"
    skill.mkdir(parents=True)
    content = "---\nname: omarchy\n---\n# Omarchy Skill\n"
    (skill / "SKILL.md").write_text(content, encoding="utf-8")

    environment = detect_omarchy(
        environ={"HOME": str(home), "OMARCHY_PATH": "/usr/share/omarchy"},
        home=home,
        command_lookup=_which_omarchy,
    )

    descriptor = build_omarchy_skill_descriptor(environment)

    assert descriptor is not None
    assert descriptor.id == OMARCHY_SKILL_ID
    assert descriptor.name == "Omarchy"
    assert "omarchy" in descriptor.tags
    assert descriptor.metadata["external"] is True
    assert descriptor.metadata["skill_file"] == str(skill / "SKILL.md")
    assert descriptor.estimated_tokens == len(content.encode("utf-8")) // 4


def test_descriptor_is_absent_without_skill(tmp_path: Path) -> None:
    home = tmp_path / "home"
    environment = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
    )

    assert build_omarchy_skill_descriptor(environment) is None


def test_register_external_skill(tmp_path: Path) -> None:
    home = tmp_path / "home"
    skill = home / ".hermes" / "skills" / "omarchy"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("omarchy", encoding="utf-8")

    environment = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=_which_nothing,
    )
    orchestrator = AdaptiveSkillOrchestrator()

    assert register_omarchy_skill(orchestrator, environment) is True

    registered = orchestrator._repository.get(OMARCHY_SKILL_ID)
    assert registered is not None
    assert registered.name == "Omarchy"


def test_register_returns_false_without_skill(tmp_path: Path) -> None:
    environment = detect_omarchy(
        environ={"HOME": str(tmp_path / "home")},
        home=tmp_path / "home",
        command_lookup=_which_nothing,
    )
    orchestrator = AdaptiveSkillOrchestrator()

    assert register_omarchy_skill(orchestrator, environment) is False
    assert orchestrator._repository.get(OMARCHY_SKILL_ID) is None
