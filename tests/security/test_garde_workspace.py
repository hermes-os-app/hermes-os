from __future__ import annotations

from config.hooks.garde_workspace import verdict


def _charge(outil: str, **tool_input: object) -> dict:
    return {"tool_name": outil, "tool_input": tool_input}


def test_terminal_refuse_cwd_absolu_hors_workspace() -> None:
    decision = verdict(
        _charge("terminal", cwd="/tmp", command="pwd"),
        "/home/camille/Projects/Hermes-OS",
    )
    assert decision is not None
    assert decision["action"] == "block"
    assert "/tmp" in decision["message"]


def test_terminal_accepte_cwd_relatif_dans_workspace() -> None:
    decision = verdict(
        _charge("terminal", cwd="backend", command="pwd"),
        "/home/camille/Projects/Hermes-OS",
    )
    assert decision is None


def test_terminal_refuse_cd_hors_workspace() -> None:
    decision = verdict(
        _charge("terminal", command="cd /tmp && touch note.txt"),
        "/home/camille/Projects/Hermes-OS",
    )
    assert decision is not None
    assert decision["action"] == "block"
    assert "/tmp" in decision["message"]


def test_terminal_accepte_cd_relatif_dans_workspace() -> None:
    decision = verdict(
        _charge("terminal", command="cd backend && python -m pytest"),
        "/home/camille/Projects/Hermes-OS",
    )
    assert decision is None
