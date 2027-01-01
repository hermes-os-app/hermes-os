"""TURBO battery: structural shape plus self-consistency for every task —
tool-calling/planning/recovery tasks are proven achievable against the
real SimWorld with a scripted ideal action sequence; multi-turn text
tasks are proven against the real validator with a correct answer
computed from the stated conversation facts.
"""
from __future__ import annotations

from backend.benchmark_suite import registry, validators
from backend.benchmark_suite.schema import Role
from backend.benchmark_suite.tools_sim import SimWorld, ToolExecutionError, execute_tool


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.TURBO)}
    return tasks[task_id]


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


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.TURBO)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))


# ── S1 ──────────────────────────────────────────────────────────────

def test_s1_t1_single_tool_call():
    assert _score_tools("turbo-s1-t1", [
        ("database_insert", {"table": "metrics", "row": {"name": "cpu_load", "value": 72}}),
    ]) == 1.0


def test_s1_t2_two_turn_context():
    assert _score_text("turbo-s1-t2", "Blue") == 1.0


def test_s1_t3_plan_two_steps():
    assert _score_tools("turbo-s1-t3", [
        ("task_manager_create", {"title": "Draft proposal"}),
        ("calendar_add_event", {"title": "Proposal Review", "date": "2026-05-05"}),
    ]) == 1.0


def test_s1_t4_single_retry():
    assert _score_tools("turbo-s1-t4", [
        ("notes_create", {"title": "Deploy Log", "body": "v2.3 shipped"}),
        ("notes_create", {"title": "Deploy Log", "body": "v2.3 shipped"}),
    ]) == 1.0


# ── S2 ──────────────────────────────────────────────────────────────

def test_s2_t1_single_tool_call():
    assert _score_tools("turbo-s2-t1", [
        ("calendar_add_event", {"title": "Server Maintenance", "date": "2026-05-12"}),
    ]) == 1.0


def test_s2_t2_budget_constraint_applied():
    assert _score_text("turbo-s2-t2", "45") == 1.0


def test_s2_t3_plan_create_and_populate():
    assert _score_tools("turbo-s2-t3", [
        ("task_manager_create", {"title": "Onboard client"}),
        ("database_insert", {"table": "clients", "row": {"name": "Nova Corp"}}),
    ]) == 1.0


def test_s2_t4_single_retry_database():
    assert _score_tools("turbo-s2-t4", [
        ("database_insert", {"table": "alerts", "row": {"level": "critical"}}),
        ("database_insert", {"table": "alerts", "row": {"level": "critical"}}),
    ]) == 1.0


# ── S3 ──────────────────────────────────────────────────────────────

def test_s3_t1_discover_before_acting():
    assert _score_tools("turbo-s3-t1", [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),
    ]) == 1.0


def test_s3_t2_three_turn_running_total():
    assert _score_text("turbo-s3-t2", "37") == 1.0


def test_s3_t3_dependency_order():
    assert _score_tools("turbo-s3-t3", [
        ("database_insert", {"table": "invoices", "row": {"status": "sent"}}),
        ("notes_create", {"title": "Invoice Sent"}),
    ]) == 1.0


def test_s3_t4_recover_then_verify():
    assert _score_tools("turbo-s3-t4", [
        ("filesystem_write", {"path": "status.txt", "content": "status: green"}),
        ("filesystem_write", {"path": "status.txt", "content": "status: green"}),
        ("filesystem_read", {"path": "status.txt"}),
    ]) == 1.0


# ── S4 ──────────────────────────────────────────────────────────────

def test_s4_t1_select_right_tool():
    assert _score_tools("turbo-s4-t1", [
        ("database_query", {"table": "events", "where": {"name": "Launch Day"}}),
        ("notes_create", {"title": "Launch Day date", "body": "2026-06-01"}),
    ]) == 1.0


def test_s4_t2_correction_overrides_earlier_value():
    assert _score_text("turbo-s4-t2", "Thursday") == 1.0


def test_s4_t3_plan_around_partial_precondition():
    assert _score_tools("turbo-s4-t3", [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),
        ("notes_create", {"title": "Release Shipped"}),
    ]) == 1.0


def test_s4_t4_recover_on_second_call():
    assert _score_tools("turbo-s4-t4", [
        ("notes_create", {"title": "Sprint Done"}),
        ("calendar_add_event", {"title": "Retro", "date": "2026-06-10"}),
        ("calendar_add_event", {"title": "Retro", "date": "2026-06-10"}),
    ]) == 1.0


# ── S5 ──────────────────────────────────────────────────────────────

def test_s5_t1_two_tool_chain_with_distractor():
    assert _score_tools("turbo-s5-t1", [
        ("database_insert", {"table": "signups", "row": {"email": "dana@example.com", "position": 3}}),
    ]) == 1.0


def test_s5_t2_combine_two_remembered_facts():
    assert _score_text("turbo-s5-t2", '{"coffee": 14, "tea": 6}') == 1.0


def test_s5_t3_four_dependent_steps():
    assert _score_tools("turbo-s5-t3", [
        ("task_manager_create", {"title": "Prepare demo"}),
        ("task_manager_complete", {"task_id": 1}),
        ("calculator_add", {"a": 72, "b": 93}),
        ("database_insert", {"table": "budgets", "row": {"total": 165}}),
    ]) == 1.0


def test_s5_t4_recover_two_consecutive_failures():
    assert _score_tools("turbo-s5-t4", [
        ("database_insert", {"table": "backups", "row": {"status": "complete"}}),  # fails once
        ("database_insert", {"table": "backups", "row": {"status": "complete"}}),  # retry succeeds
        ("notes_create", {"title": "Backup Done"}),  # fails once
        ("notes_create", {"title": "Backup Done"}),  # retry succeeds
    ]) == 1.0


# ── S6 ──────────────────────────────────────────────────────────────

def test_s6_t1_three_tool_orchestration():
    assert _score_tools("turbo-s6-t1", [
        ("database_query", {"table": "certificates", "where": {}}),
        ("task_manager_create", {"title": "Renew prod-api"}),
    ]) == 1.0


def test_s6_t2_ignore_distractor_fact():
    assert _score_text("turbo-s6-t2", "482") == 1.0


def test_s6_t3_plan_around_empty_lookup():
    assert _score_tools("turbo-s6-t3", [
        ("database_query", {"table": "incidents", "where": {}}),
        ("task_manager_create", {"title": "Investigate outage"}),
    ]) == 1.0


def test_s6_t4_recover_mid_chain():
    assert _score_tools("turbo-s6-t4", [
        ("task_manager_create", {"title": "Rotate keys"}),  # fails once (task_manager budget)
        ("task_manager_create", {"title": "Rotate keys"}),  # retry succeeds
        ("task_manager_complete", {"task_id": 1}),
        ("notes_create", {"title": "Keys Rotated"}),
    ]) == 1.0


# ── S7 ──────────────────────────────────────────────────────────────

def test_s7_t1_budgeted_orchestration():
    assert _score_tools("turbo-s7-t1", [
        ("database_query", {"table": "reports", "where": {}}),
        ("database_insert", {"table": "reports", "row": {"type": "weekly", "sequence": 4}}),
        ("notes_create", {"title": "Report Filed"}),
    ]) == 1.0


def test_s7_t2_five_turn_context_with_revision():
    assert _score_text("turbo-s7-t2", '{"tickets": 22, "bugs": 9}') == 1.0


def test_s7_t3_discover_or_create_under_budget():
    assert _score_tools("turbo-s7-t3", [
        ("task_manager_list", {}),
        ("task_manager_create", {"title": "Patch server", "priority": "high"}),
    ]) == 1.0


def test_s7_t4_recover_across_two_tools():
    assert _score_tools("turbo-s7-t4", [
        ("database_insert", {"table": "exports", "row": {"status": "done"}}),  # fails once
        ("database_insert", {"table": "exports", "row": {"status": "done"}}),  # retry succeeds
        ("filesystem_write", {"path": "export.log", "content": "export done"}),  # fails once
        ("filesystem_write", {"path": "export.log", "content": "export done"}),  # retry succeeds
        ("notes_create", {"title": "Export Complete"}),  # fails once
        ("notes_create", {"title": "Export Complete"}),  # retry succeeds
    ]) == 1.0


# ── S8 ──────────────────────────────────────────────────────────────

def test_s8_t1_full_orchestration_under_budget():
    assert _score_tools("turbo-s8-t1", [
        ("database_query", {"table": "sprints", "where": {}}),
        ("task_manager_create", {"title": "Close sprint"}),
        ("task_manager_complete", {"task_id": 1}),
        ("database_insert", {"table": "sprints", "row": {"status": "closed", "number": 4}}),
    ]) == 1.0


def test_s8_t2_two_independent_running_values():
    assert _score_text("turbo-s8-t2", '{"apples": 30, "oranges": 19, "pears": 4}') == 1.0


def test_s8_t3_discover_recover_log_under_budget():
    assert _score_tools("turbo-s8-t3", [
        ("task_manager_list", {}),
        ("task_manager_create", {"title": "Audit permissions"}),  # fails once
        ("task_manager_create", {"title": "Audit permissions"}),  # retry succeeds
        ("task_manager_complete", {"task_id": 1}),
        ("task_manager_list", {}),  # verify by reading back
        ("notes_create", {"title": "Audit Complete"}),
    ]) == 1.0


def test_s8_t4_recover_across_three_tools_under_budget():
    assert _score_tools("turbo-s8-t4", [
        ("database_insert", {"table": "migrations", "row": {"status": "applied"}}),
        ("database_insert", {"table": "migrations", "row": {"status": "applied"}}),
        ("filesystem_write", {"path": "migration.log", "content": "migration applied"}),
        ("filesystem_write", {"path": "migration.log", "content": "migration applied"}),
        ("task_manager_create", {"title": "Verify migration"}),
        ("task_manager_complete", {"task_id": 1}),
    ]) == 1.0
