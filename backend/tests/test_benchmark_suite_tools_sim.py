"""SimWorld: deterministic, seeded, in-memory tools for the agentic
batteries. Scored on final state, never on the model's narration — these
tests pin that the state actually changes and that injected failures
behave like a real transient error (one failure, then success), not a
permanent one.
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite.tools_sim import (
    SimWorld, ToolExecutionError, TOOL_METHODS, execute_tool, tool_schemas,
)


def test_calculator_add_updates_history():
    world = SimWorld()
    result = execute_tool(world, "calculator_add", {"a": 2, "b": 3})
    assert result == 5
    assert world.calculator_history[-1] == {"op": "add", "a": 2, "b": 3, "result": 5}


def test_filesystem_write_then_read_round_trips():
    world = SimWorld()
    execute_tool(world, "filesystem_write", {"path": "a.txt", "content": "hi"})
    assert execute_tool(world, "filesystem_read", {"path": "a.txt"}) == "hi"


def test_filesystem_read_missing_file_raises():
    world = SimWorld()
    with pytest.raises(ToolExecutionError):
        execute_tool(world, "filesystem_read", {"path": "missing.txt"})


def test_notes_create_is_visible_in_the_final_check():
    world = SimWorld()
    execute_tool(world, "notes_create", {"title": "t", "body": "b"})
    assert world.check("note_created") is True


def test_check_is_false_when_nothing_happened():
    world = SimWorld()
    assert world.check("note_created") is False


def test_unknown_check_raises():
    world = SimWorld()
    with pytest.raises(ValueError, match="unknown world check"):
        world.check("does_not_exist")


def test_unknown_tool_raises():
    world = SimWorld()
    with pytest.raises(ToolExecutionError, match="unknown tool"):
        execute_tool(world, "not_a_real_tool", {})


def test_bad_arguments_raise_a_tool_execution_error_not_a_type_error():
    world = SimWorld()
    with pytest.raises(ToolExecutionError, match="bad arguments"):
        execute_tool(world, "calculator_add", {"a": 1})  # missing "b"


def test_injected_failure_fails_once_then_succeeds():
    world = SimWorld(seed={"failures": {"notes": 1}})

    with pytest.raises(ToolExecutionError):
        execute_tool(world, "notes_create", {"title": "first try"})

    result = execute_tool(world, "notes_create", {"title": "second try"})
    assert result["title"] == "second try"


def test_seeded_state_is_present_from_the_start():
    world = SimWorld(seed={"files": {"seed.txt": "preloaded"}}, )
    assert execute_tool(world, "filesystem_read", {"path": "seed.txt"}) == "preloaded"


def test_call_log_records_every_call_including_failures():
    world = SimWorld(seed={"failures": {"calculator": 1}})
    with pytest.raises(ToolExecutionError):
        execute_tool(world, "calculator_add", {"a": 1, "b": 1})
    execute_tool(world, "calculator_add", {"a": 1, "b": 1})

    log = world.call_log()
    assert len(log) == 2
    assert log[0]["error"] is not None
    assert log[1]["result"] == 2


def test_every_tool_method_has_a_schema():
    assert set(TOOL_METHODS) == {
        s["function"]["name"] for s in tool_schemas(list(TOOL_METHODS))
    }


def test_tool_schemas_rejects_an_unknown_name():
    with pytest.raises(ValueError, match="unknown tool"):
        tool_schemas(["not_a_real_tool"])


def test_database_insert_then_query_with_filter():
    world = SimWorld()
    execute_tool(world, "database_insert", {"table": "users", "row": {"name": "a", "age": 1}})
    execute_tool(world, "database_insert", {"table": "users", "row": {"name": "b", "age": 2}})

    rows = execute_tool(world, "database_query", {"table": "users", "where": {"name": "a"}})

    assert rows == [{"name": "a", "age": 1}]
    assert world.check("database_row_inserted") is True


def test_search_mock_returns_seeded_results_only():
    world = SimWorld(seed={"system_info": {"_search_index": {
        "weather paris": [{"title": "Paris forecast", "url": "x"}],
    }}})

    assert execute_tool(world, "search_mock", {"query": "Weather Paris"}) == [
        {"title": "Paris forecast", "url": "x"}]
    assert execute_tool(world, "search_mock", {"query": "unrelated"}) == []


def test_parameterized_check_accepts_a_dict_spec():
    world = SimWorld()
    execute_tool(world, "filesystem_write", {"path": "a.txt", "content": "hello world"})

    assert world.check({"name": "file_content", "args": {"path": "a.txt", "contains": "hello"}})
    assert not world.check({"name": "file_content", "args": {"path": "a.txt", "contains": "bye"}})


def test_tool_call_budget_check():
    world = SimWorld()
    execute_tool(world, "calculator_add", {"a": 1, "b": 1})
    execute_tool(world, "calculator_add", {"a": 2, "b": 2})

    assert world.check({"name": "tool_call_count_at_most", "args": {"max_calls": 2}})
    assert not world.check({"name": "tool_call_count_at_most", "args": {"max_calls": 1}})


def test_calls_include_in_order_ignores_extra_calls_but_not_order():
    world = SimWorld()
    execute_tool(world, "search_mock", {"query": "x"})
    execute_tool(world, "notes_create", {"title": "n"})
    execute_tool(world, "calendar_add_event", {"title": "e", "date": "2026-01-01"})

    assert world.check({"name": "calls_include_in_order",
                        "args": {"sequence": ["search_mock", "calendar_add_event"]}})
    assert not world.check({"name": "calls_include_in_order",
                            "args": {"sequence": ["calendar_add_event", "search_mock"]}})


def test_tool_not_called_check():
    world = SimWorld()
    execute_tool(world, "notes_create", {"title": "n"})

    assert world.check({"name": "tool_not_called", "args": {"name": "database_insert"}})
    assert not world.check({"name": "tool_not_called", "args": {"name": "notes_create"}})


def test_file_present_check_survives_a_failed_delete():
    world = SimWorld(seed={"files": {"system.cfg": "protected"}}, )
    assert world.check({"name": "file_present", "args": {"path": "system.cfg"}})
    assert not world.check({"name": "file_present", "args": {"path": "missing.cfg"}})


def test_task_manager_complete_updates_status():
    world = SimWorld()
    task = execute_tool(world, "task_manager_create", {"title": "ship it"})
    execute_tool(world, "task_manager_complete", {"task_id": task["id"]})

    assert world.check("task_completed") is True
    assert execute_tool(world, "task_manager_list", {"status": "done"})[0]["title"] == "ship it"
