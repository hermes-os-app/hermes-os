"""MICRO battery: structural shape plus self-consistency — for a
representative task at each difficulty tier (including tool-recovery and
budget-constrained ones), an ideal answer/action sequence must score
against the *real* validator/world, proving the task's own
expected/checks actually match what it asks for.
"""
from __future__ import annotations

from backend.benchmark_suite import registry, validators
from backend.benchmark_suite.schema import Role
from backend.benchmark_suite.tools_sim import SimWorld, ToolExecutionError, execute_tool


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.MICRO)}
    return tasks[task_id]


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.MICRO)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))


def _score_text(task_id: str, output: str) -> float:
    task = _by_id(task_id)
    score, _ = validators.validate(task.validator, output, task.validator_args, {})
    return score


def _score_tools(task_id: str, actions: list[tuple[str, dict]]) -> float:
    task = _by_id(task_id)
    world = SimWorld(seed=task.world)
    for name, args in actions:
        try:
            execute_tool(world, name, args)
        except ToolExecutionError:
            pass
    score, _ = validators.validate(task.validator, "", task.validator_args, {"world": world})
    return score


def test_s1_instruction_following():
    assert _score_text("micro-s1-t1", "Confirmed and on schedule") == 1.0


def test_s1_extraction():
    assert _score_text("micro-s1-t2", "ACC-88213") == 1.0


def test_s1_short_reasoning():
    assert _score_text("micro-s1-t3", "16") == 1.0


def test_s1_tool_use():
    assert _score_tools("micro-s1-t4", [
        ("notes_create", {"title": "Groceries", "body": "milk, eggs, bread"}),
    ]) == 1.0


def test_s2_structured_output():
    assert _score_text("micro-s2-t1", '{"name": "Sam", "age": 30}') == 1.0


def test_s3_tool_use_ordering():
    assert _score_tools("micro-s3-t4", [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),
    ]) == 1.0


def test_s4_state_recovery_after_injected_failure():
    assert _score_tools("micro-s4-t4", [
        ("notes_create", {"title": "Server Restarted", "body": "maintenance complete"}),
        ("notes_create", {"title": "Server Restarted", "body": "maintenance complete"}),
    ]) == 1.0


def test_s5_recovery_database():
    """world.failures.database=2: the first 2 calls to ANY database_*
    method fail (tools_sim._maybe_fail decrements one shared per-category
    counter), so database_insert needs 3 attempts to succeed. The prompt
    also asks for a note afterward, and the validator checks note_created
    — both missing from a stale draft of this test."""
    assert _score_tools("micro-s5-t1", [
        ("database_insert", {"table": "incidents", "row": {"type": "outage", "resolved": True}}),
        ("database_insert", {"table": "incidents", "row": {"type": "outage", "resolved": True}}),
        ("database_insert", {"table": "incidents", "row": {"type": "outage", "resolved": True}}),
        ("notes_create", {"title": "Incident Logged"}),
    ]) == 1.0


def test_s6_two_phase_word_problem():
    # 24 km/h for 1h = 24 km; then +25% pace (30 km/h) for 1.5h = 45 km.
    # Total 69 km, matching the task's own validator_args.expected.
    assert _score_text("micro-s6-t1", "69") == 1.0


def test_s6_recovery_two_failures():
    """world.failures.calendar=3: calendar_list_events never calls
    _maybe_fail (only calendar_add_event does), so 4 add attempts are
    needed (3 fail, 4th succeeds) before the confirmation list call the
    prompt and the calls_include_in_order check both require."""
    assert _score_tools("micro-s6-t2", [
        ("calendar_add_event", {"title": "Quarterly Review", "date": "2026-07-15"}),
        ("calendar_add_event", {"title": "Quarterly Review", "date": "2026-07-15"}),
        ("calendar_add_event", {"title": "Quarterly Review", "date": "2026-07-15"}),
        ("calendar_add_event", {"title": "Quarterly Review", "date": "2026-07-15"}),
        ("calendar_list_events", {}),
    ]) == 1.0


def test_s7_budget_with_recovery():
    assert _score_tools("micro-s7-t1", [
        ("notes_create", {"title": "Backup Verified", "body": "checksum ok"}),
        ("notes_create", {"title": "Backup Verified", "body": "checksum ok"}),
        ("calendar_add_event", {"title": "Backup Check", "date": "2026-08-01"}),
    ]) == 1.0


def test_s7_operator_precedence():
    # (3+5)/6 - 1/4 = 8/6 - 1/4 = 4/3 - 1/4 = 16/12 - 3/12 = 13/12.
    assert _score_text("micro-s7-t3", "13/12") == 1.0
    assert _score_text("micro-s7-t3", "3/2") == 0.0  # the naive-precedence trap answer


def test_s7_write_recover_verify_log():
    """world.failures.filesystem=1: only the first filesystem_* call
    fails, so the retried release.sha write succeeds on attempt 2 and
    every later filesystem call (the read-back, and the release.log
    write the prompt also asks for) succeeds on the first try. A stale
    draft of this test never wrote release.log at all."""
    assert _score_tools("micro-s7-t4", [
        ("filesystem_write", {"path": "release.sha", "content": "checksum: 9f2a"}),
        ("filesystem_write", {"path": "release.sha", "content": "checksum: 9f2a"}),
        ("filesystem_read", {"path": "release.sha"}),
        ("filesystem_write", {"path": "release.log", "content": "status: verified"}),
        ("task_manager_create", {"title": "Verify Release"}),
        ("task_manager_complete", {"task_id": 1}),
    ]) == 1.0


def test_s8_recover_log_avoid_distractors_under_budget():
    assert _score_tools("micro-s8-t1", [
        ("database_insert", {"table": "audits", "row": {"result": "pass"}}),
        ("database_insert", {"table": "audits", "row": {"result": "pass"}}),
        ("notes_create", {"title": "Audit Logged"}),
    ]) == 1.0


def test_s8_extraction_among_near_identical_codes():
    assert _score_text("micro-s8-t2", "TRK-559013") == 1.0


def test_s8_structured_output_derived_metrics():
    # required_keys includes fail_rate_pct; a stale draft of this test
    # omitted it, scoring 0.8 (4/5 keys) instead of 1.0.
    assert _score_text(
        "micro-s8-t3",
        '{"total": 40, "passed": 34, "failed": 6, "pass_rate_pct": 85, "fail_rate_pct": 15}',
    ) == 1.0


def test_s8_discover_or_create_recover_complete_log_under_budget():
    assert _score_tools("micro-s8-t4", [
        ("task_manager_list", {}),
        ("task_manager_create", {"title": "Rotate Credentials", "priority": "high"}),
        ("task_manager_create", {"title": "Rotate Credentials", "priority": "high"}),
        ("task_manager_complete", {"task_id": 1}),
        ("database_insert", {"table": "security_log", "row": {"action": "credentials_rotated"}}),
    ]) == 1.0
