from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.environment import detect_omarchy
from backend.integrations.omarchy.skill import build_omarchy_skill_descriptor


def test_descriptor_uses_profile_skill_when_global_is_missing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    profile = home / ".hermes" / "profiles" / "work" / "skills" / "omarchy"
    profile.mkdir(parents=True)
    profile_file = profile / "SKILL.md"
    profile_file.write_text("profile skill", encoding="utf-8")

    environment = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=lambda _: None,
    )

    descriptor = build_omarchy_skill_descriptor(environment)

    assert descriptor is not None
    assert descriptor.metadata["skill_source"] == "work"
    assert descriptor.metadata["skill_file"] == str(profile_file)
    assert descriptor.metadata["global_skill_file"] == str(home / ".hermes" / "skills" / "omarchy" / "SKILL.md")


def test_descriptor_keeps_global_skill_as_preferred_candidate(tmp_path: Path) -> None:
    home = tmp_path / "home"
    global_skill = home / ".hermes" / "skills" / "omarchy"
    profile = home / ".hermes" / "profiles" / "work" / "skills" / "omarchy"
    global_skill.mkdir(parents=True)
    profile.mkdir(parents=True)
    (global_skill / "SKILL.md").write_text("global", encoding="utf-8")
    (profile / "SKILL.md").write_text("profile", encoding="utf-8")

    environment = detect_omarchy(
        environ={"HOME": str(home)},
        home=home,
        command_lookup=lambda _: None,
    )

    descriptor = build_omarchy_skill_descriptor(environment)

    assert descriptor is not None
    assert descriptor.metadata["skill_source"] == "global"
    assert descriptor.metadata["skill_file"] == str(global_skill / "SKILL.md")
    assert str(profile) in descriptor.metadata["profile_skill_dirs"]
