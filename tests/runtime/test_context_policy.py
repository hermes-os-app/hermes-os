from backend.runtime.context_policy import effective_context, profile_for


def test_conversation_does_not_inherit_large_role_window() -> None:
    assert effective_context("conversation", 131072) == 8192


def test_code_is_bounded_to_focused_window() -> None:
    assert effective_context("code_generation", 65536) == 16384


def test_reasoning_can_use_deeper_context() -> None:
    assert effective_context("reasoning", 131072) == 65536


def test_explicit_request_is_still_bounded_by_profile() -> None:
    assert effective_context("conversation", 131072, requested=65536) == 8192
    assert effective_context("long-context", 131072, requested=65536) == 65536


def test_unknown_task_is_conservative() -> None:
    assert profile_for("unexpected-task").name == "interactive"
    assert effective_context("unexpected-task", 131072) == 8192
