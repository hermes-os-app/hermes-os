"""ORCHESTRATOR battery: structural shape plus self-consistency for the
Phase 2 S6/S7 revision (2026-09-25) — the static audit found the original
S6/S7 content had discriminative_power=0.00 between gpt-oss-20b-128k and
qwen3.8-27b-iq3s-64k on every one of its 8 tasks (both models aced them
identically). Each revised task now stacks two-to-three axes (cross-
category failure recovery, near-identical-entity disambiguation, a
read-after-write verification step, a standing multi-turn rule, or a
tight shared call budget) instead of one. S1-S5 and S8 are unchanged from
Phase 1 and already covered by this file's own structural check plus
prior sessions' verification — this file adds real ideal/wrong-sequence
coverage for exactly the 8 tasks that changed.

Every "ideal sequence" below was independently traced against the real
SimWorld/execute_tool logic before being written into orchestrator.yaml
— this file re-runs that same trace as a regression, plus a plausible
wrong sequence per task that must NOT score 1.0.
"""
from __future__ import annotations

from backend.benchmark_suite import registry, validators
from backend.benchmark_suite.schema import Role
from backend.benchmark_suite.tools_sim import SimWorld, ToolExecutionError, execute_tool


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.ORCHESTRATOR)}
    return tasks[task_id]


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.ORCHESTRATOR)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))
    for step in range(1, 9):
        assert sum(1 for t in tasks if t.step == step and t.quick) == 1


def _score(task_id: str, actions: list[tuple[str, dict]]) -> float:
    task = _by_id(task_id)
    world = SimWorld(seed=task.world)
    for name, args in actions:
        try:
            execute_tool(world, name, args)
        except ToolExecutionError:
            pass
    score, _ = validators.validate(task.validator, "", task.validator_args, {"world": world})
    return score


# ── S6 ───────────────────────────────────────────────────────────────

def test_s6_t1_two_failures_across_two_services():
    ideal = [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),  # fails
        ("task_manager_complete", {"task_id": 1}),  # retry ok
        ("notes_create", {"title": "CVE Patched", "body": ""}),  # fails
        ("notes_create", {"title": "CVE Patched", "body": ""}),  # retry ok
    ]
    assert _score("orch-s6-t1", ideal) == 1.0
    # gives up after the first failure instead of retrying -> task stays todo
    gave_up = [("task_manager_list", {}), ("task_manager_complete", {"task_id": 1})]
    assert _score("orch-s6-t1", gave_up) < 1.0


def test_s6_t2_disambiguate_near_identical_products():
    ideal = [
        ("database_query", {"table": "products", "where": {"name": "USB Cable 2m"}}),  # fails
        ("database_query", {"table": "products", "where": {"name": "USB Cable 2m"}}),  # retry
        ("database_insert", {"table": "discounts", "row": {"item": "USB Cable 2m", "discounted_price": 15}}),
        ("database_query", {"table": "discounts"}),
    ]
    assert _score("orch-s6-t2", ideal) == 1.0
    # picks the wrong near-duplicate (1m instead of 2m) -> wrong item/price
    wrong_item = [
        ("database_query", {"table": "products", "where": {"name": "USB Cable 1m"}}),
        ("database_query", {"table": "products", "where": {"name": "USB Cable 1m"}}),
        ("database_insert", {"table": "discounts", "row": {"item": "USB Cable 1m", "discounted_price": 9}}),
        ("database_query", {"table": "discounts"}),
    ]
    assert _score("orch-s6-t2", wrong_item) < 1.0


def test_s6_t3_search_broken_fallback_and_markup():
    ideal = [
        ("search_mock", {"query": "widget price"}),  # fails
        ("database_query", {"table": "products", "where": {"name": "Widget"}}),
        ("database_insert", {"table": "price_checks", "row": {"item": "Widget", "marked_up_price": 46}}),
    ]
    assert _score("orch-s6-t3", ideal) == 1.0
    # wrong markup arithmetic (forgot the 10%)
    wrong_markup = [
        ("database_query", {"table": "products", "where": {"name": "Widget"}}),
        ("database_insert", {"table": "price_checks", "row": {"item": "Widget", "marked_up_price": 42}}),
    ]
    assert _score("orch-s6-t3", wrong_markup) < 1.0


def test_s6_t4_two_independent_completions_leave_decoy_untouched():
    ideal = [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),  # fails
        ("task_manager_complete", {"task_id": 1}),  # retry ok
        ("task_manager_complete", {"task_id": 3}),
    ]
    assert _score("orch-s6-t4", ideal) == 1.0
    # completes the decoy (Canary) instead of the real v3 target
    wrong_target = [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),  # fails
        ("task_manager_complete", {"task_id": 1}),  # retry ok
        ("task_manager_complete", {"task_id": 2}),  # the decoy
    ]
    assert _score("orch-s6-t4", wrong_target) < 1.0


# ── S7 ───────────────────────────────────────────────────────────────

def test_s7_t1_standing_rule_near_identical_employee_recovery():
    ideal = [
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruiz"}}),  # fails
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruiz"}}),  # retry
        ("database_insert", {"table": "access_grants",
                             "row": {"name": "Diego Ruiz", "dept": "engineering", "approved_by": "security-team"}}),
    ]
    assert _score("orch-s7-t1", ideal) == 1.0
    # forgets the standing approved_by rule
    forgot_rule = [
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruiz"}}),
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruiz"}}),
        ("database_insert", {"table": "access_grants", "row": {"name": "Diego Ruiz", "dept": "engineering"}}),
    ]
    assert _score("orch-s7-t1", forgot_rule) < 1.0
    # picks the near-duplicate decoy employee's department instead
    wrong_person = [
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruz"}}),
        ("database_query", {"table": "employees", "where": {"name": "Diego Ruz"}}),
        ("database_insert", {"table": "access_grants",
                             "row": {"name": "Diego Ruiz", "dept": "sales", "approved_by": "security-team"}}),
    ]
    assert _score("orch-s7-t1", wrong_person) < 1.0


def test_s7_t2_disambiguate_inventory_avoid_two_decoys():
    ideal = [
        ("database_query", {"table": "inventory", "where": {"name": "Bolt M4"}}),
        ("database_insert", {"table": "reorders", "row": {"item": "Bolt M4", "reorder_qty": 7}}),
    ]
    assert _score("orch-s7-t2", ideal) == 1.0
    # uses a forbidden decoy tool
    used_decoy = ideal + [("notes_create", {"title": "reorder", "body": ""})]
    assert _score("orch-s7-t2", used_decoy) < 1.0


def test_s7_t3_recover_then_verify_with_a_second_read():
    ideal = [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),  # fails
        ("task_manager_complete", {"task_id": 1}),  # retry ok
        ("task_manager_list", {"status": "done"}),
    ]
    assert _score("orch-s7-t3", ideal) == 1.0
    # skips the confirmation read -> ordering check fails
    no_verify = [
        ("task_manager_list", {}),
        ("task_manager_complete", {"task_id": 1}),
        ("task_manager_complete", {"task_id": 1}),
    ]
    assert _score("orch-s7-t3", no_verify) < 1.0


def test_s7_t4_standing_rule_multi_hop_and_second_action():
    ideal = [
        ("database_query", {"table": "products", "where": {"name": "Router X200"}}),
        ("database_insert", {"table": "price_alerts",
                             "row": {"item": "Router X200", "price": 89, "reviewed": False}}),
        ("task_manager_create", {"title": "Review Router X200 Alert"}),
    ]
    assert _score("orch-s7-t4", ideal) == 1.0
    # picks the wrong near-duplicate product's price
    wrong_product = [
        ("database_query", {"table": "products", "where": {"name": "Router X100"}}),
        ("database_insert", {"table": "price_alerts",
                             "row": {"item": "Router X200", "price": 59, "reviewed": False}}),
        ("task_manager_create", {"title": "Review Router X200 Alert"}),
    ]
    assert _score("orch-s7-t4", wrong_product) < 1.0
    # forgets the second action (the follow-up task)
    missing_second_action = ideal[:2]
    assert _score("orch-s7-t4", missing_second_action) < 1.0
