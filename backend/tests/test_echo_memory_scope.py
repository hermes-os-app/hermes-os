"""G-2 — Echo must keep by-id memory mutations inside the caller scope."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from backend.agents.echo import EchoAgent


def _echo_with_session(session):
    echo = EchoAgent.__new__(EchoAgent)
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session
    echo._session_factory = factory
    return echo, factory


def test_forget_delegates_with_project_scope():
    session = MagicMock()
    echo, factory = _echo_with_session(session)

    with patch("backend.agents.echo.project_memory.delete_memory_for_scope", return_value=True) as scoped_delete:
        assert echo.forget("memory-p1", project_id="p1") is True

    scoped_delete.assert_called_once_with(session, "memory-p1", project_id="p1")
    factory.assert_called_once_with()


def test_forget_defaults_to_permanent_scope_only():
    session = MagicMock()
    echo, _ = _echo_with_session(session)

    with patch("backend.agents.echo.project_memory.delete_memory_for_scope", return_value=False) as scoped_delete:
        assert echo.forget("memory-global") is False

    scoped_delete.assert_called_once_with(session, "memory-global", project_id=None)


def test_promouvoir_delegates_with_project_scope():
    session = MagicMock()
    echo, _ = _echo_with_session(session)
    promoted = object()

    with patch("backend.agents.echo.project_memory.promote_memory_for_scope", return_value=promoted) as scoped_promote:
        assert echo.promouvoir("memory-p1", par="human-review", project_id="p1") is promoted

    scoped_promote.assert_called_once_with(
        session,
        "memory-p1",
        project_id="p1",
        par="human-review",
    )


def test_promouvoir_defaults_to_permanent_scope_only():
    session = MagicMock()
    echo, _ = _echo_with_session(session)
    promoted = object()

    with patch("backend.agents.echo.project_memory.promote_memory_for_scope", return_value=promoted) as scoped_promote:
        assert echo.promouvoir("memory-global", par="human-review") is promoted

    scoped_promote.assert_called_once_with(
        session,
        "memory-global",
        project_id=None,
        par="human-review",
    )
