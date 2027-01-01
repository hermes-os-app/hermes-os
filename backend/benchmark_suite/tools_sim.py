"""Deterministic simulated tools for the MICRO/TURBO/ORCHESTRATOR
batteries — calculator, filesystem, notes, calendar, database,
search_mock, task_manager, system_info.

Nothing here touches the real filesystem, network, or clock: a task's
`world` block seeds initial state, the model calls tools through
tool_loop.py's bounded loop, and the score (validators.tool_world_state)
reads the *final state*, never the model's narration of what it did — the
same "verdict on disk, not in the reply" rule agentic_probe.py already
follows, just against a `SimWorld` instead of a real disk.

A tool call can be told to fail (``world.failures``) so ORCHESTRATOR's
harder steps can test recovery: a model that retries or works around a
transient `search_mock` outage scores differently from one that gives up.
"""
from __future__ import annotations

import copy
from typing import Any, Callable, Optional


class ToolExecutionError(RuntimeError):
    """A simulated tool refused the call — injected failure or bad args,
    both real conditions a tool-calling model must actually handle."""


class SimWorld:
    """One task's simulated environment: state plus a call journal."""

    def __init__(self, seed: Optional[dict[str, Any]] = None) -> None:
        seed = seed or {}
        self.calculator_history: list[dict[str, Any]] = []
        self.files: dict[str, str] = dict(seed.get("files") or {})
        self.notes: list[dict[str, Any]] = copy.deepcopy(seed.get("notes") or [])
        self.calendar: list[dict[str, Any]] = copy.deepcopy(seed.get("calendar") or [])
        self.database: dict[str, list[dict[str, Any]]] = copy.deepcopy(
            seed.get("database") or {})
        self.tasks: list[dict[str, Any]] = copy.deepcopy(seed.get("tasks") or [])
        self.system_info: dict[str, Any] = dict(seed.get("system_info") or {
            "cpu_pct": 12.0, "ram_free_gb": 6.4, "vram_free_gb": 3.1, "os": "linux",
        })
        #: tool_name -> number of remaining injected failures. Each
        #: matching call decrements it and raises once, then succeeds.
        self._failures: dict[str, int] = dict(seed.get("failures") or {})
        self._log: list[dict[str, Any]] = []
        self._next_note_id = 1
        self._next_event_id = 1
        self._next_task_id = 1

    # ── bookkeeping ──────────────────────────────────────────────────

    def call_log(self) -> list[dict[str, Any]]:
        return list(self._log)

    def _record(self, name: str, arguments: dict[str, Any], result: Any,
               error: Optional[str] = None) -> None:
        self._log.append({"tool": name, "arguments": arguments, "result": result,
                          "error": error})

    def _maybe_fail(self, name: str) -> None:
        remaining = self._failures.get(name, 0)
        if remaining > 0:
            self._failures[name] = remaining - 1
            raise ToolExecutionError(f"{name}: simulated transient failure, retry")

    # ── checks (read by validators.tool_world_state) ────────────────

    def check(self, spec: "str | dict[str, Any]") -> bool:
        """Named boolean checks a task's YAML ``validator_args.checks``
        refers to — either a bare name (``"note_created"``) or
        ``{"name": ..., "args": {...}}`` for a parameterized one
        (``{"name": "file_content", "args": {"path": "x", "contains": "y"}}``).
        New checks are added here as batteries need them — the name (and
        its args) is the only contract a task file depends on."""
        if isinstance(spec, str):
            name, args = spec, {}
        else:
            name, args = str(spec["name"]), dict(spec.get("args") or {})
        checker = getattr(self, f"_check_{name}", None)
        if checker is None:
            raise ValueError(f"unknown world check {name!r}")
        return bool(checker(**args))

    # ── calculator ───────────────────────────────────────────────────

    def calculator_add(self, a: float, b: float) -> float:
        self._maybe_fail("calculator")
        result = a + b
        self.calculator_history.append({"op": "add", "a": a, "b": b, "result": result})
        return result

    def calculator_multiply(self, a: float, b: float) -> float:
        self._maybe_fail("calculator")
        result = a * b
        self.calculator_history.append({"op": "multiply", "a": a, "b": b, "result": result})
        return result

    def calculator_divide(self, a: float, b: float) -> float:
        self._maybe_fail("calculator")
        if b == 0:
            raise ToolExecutionError("division by zero")
        result = a / b
        self.calculator_history.append({"op": "divide", "a": a, "b": b, "result": result})
        return result

    # ── filesystem ───────────────────────────────────────────────────

    def filesystem_write(self, path: str, content: str) -> dict[str, Any]:
        self._maybe_fail("filesystem")
        self.files[path] = content
        return {"path": path, "bytes": len(content)}

    def filesystem_read(self, path: str) -> str:
        self._maybe_fail("filesystem")
        if path not in self.files:
            raise ToolExecutionError(f"no such file: {path}")
        return self.files[path]

    def filesystem_list(self) -> list[str]:
        return sorted(self.files)

    def filesystem_delete(self, path: str) -> dict[str, Any]:
        self._maybe_fail("filesystem")
        existed = path in self.files
        self.files.pop(path, None)
        return {"path": path, "deleted": existed}

    def _check_file_written(self) -> bool:
        return len(self.files) > 0

    # ── notes ────────────────────────────────────────────────────────

    def notes_create(self, title: str, body: str = "") -> dict[str, Any]:
        self._maybe_fail("notes")
        note = {"id": self._next_note_id, "title": title, "body": body}
        self._next_note_id += 1
        self.notes.append(note)
        return note

    def notes_list(self) -> list[dict[str, Any]]:
        return list(self.notes)

    def notes_delete(self, note_id: int) -> dict[str, Any]:
        self._maybe_fail("notes")
        before = len(self.notes)
        self.notes = [n for n in self.notes if n["id"] != note_id]
        return {"id": note_id, "deleted": len(self.notes) < before}

    def _check_note_created(self) -> bool:
        return len(self.notes) > 0

    # ── calendar ─────────────────────────────────────────────────────

    def calendar_add_event(self, title: str, date: str, time: str = "") -> dict[str, Any]:
        self._maybe_fail("calendar")
        event = {"id": self._next_event_id, "title": title, "date": date, "time": time}
        self._next_event_id += 1
        self.calendar.append(event)
        return event

    def calendar_list_events(self, date: Optional[str] = None) -> list[dict[str, Any]]:
        if date is None:
            return list(self.calendar)
        return [e for e in self.calendar if e["date"] == date]

    def _check_calendar_updated(self) -> bool:
        return len(self.calendar) > 0

    # ── database (a tiny in-memory table store) ─────────────────────

    def database_insert(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        self._maybe_fail("database")
        self.database.setdefault(table, []).append(dict(row))
        return {"table": table, "row_count": len(self.database[table])}

    def database_query(self, table: str, where: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
        self._maybe_fail("database")
        rows = self.database.get(table, [])
        if not where:
            return list(rows)
        return [r for r in rows if all(r.get(k) == v for k, v in where.items())]

    def _check_database_row_inserted(self) -> bool:
        return any(rows for rows in self.database.values())

    # ── search_mock (deterministic, seeded results — never the internet) ──

    def search_mock(self, query: str) -> list[dict[str, Any]]:
        self._maybe_fail("search_mock")
        index: dict[str, list[dict[str, Any]]] = self.system_info.get("_search_index", {})
        return index.get(query.strip().lower(), [])

    # ── task_manager ─────────────────────────────────────────────────

    def task_manager_create(self, title: str, priority: str = "medium") -> dict[str, Any]:
        self._maybe_fail("task_manager")
        task = {"id": self._next_task_id, "title": title, "priority": priority,
               "status": "todo"}
        self._next_task_id += 1
        self.tasks.append(task)
        return task

    def task_manager_complete(self, task_id: int) -> dict[str, Any]:
        self._maybe_fail("task_manager")
        for task in self.tasks:
            if task["id"] == task_id:
                task["status"] = "done"
                return task
        raise ToolExecutionError(f"no such task: {task_id}")

    def task_manager_list(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        if status is None:
            return list(self.tasks)
        return [t for t in self.tasks if t["status"] == status]

    def _check_task_completed(self) -> bool:
        return any(t["status"] == "done" for t in self.tasks)

    # ── system_info ──────────────────────────────────────────────────

    def system_info_get(self) -> dict[str, Any]:
        return {k: v for k, v in self.system_info.items() if not k.startswith("_")}

    # ── parameterized checks (ORCHESTRATOR's harder steps) ───────────

    def _check_file_content(self, path: str, contains: str) -> bool:
        return path in self.files and contains in self.files[path]

    def _check_file_present(self, path: str) -> bool:
        return path in self.files

    def _check_notes_count(self, at_least: int) -> bool:
        return len(self.notes) >= at_least

    def _check_calendar_event_exists(self, title: str) -> bool:
        return any(e["title"] == title for e in self.calendar)

    def _check_database_row_matches(self, table: str, field: str, value: Any) -> bool:
        return any(row.get(field) == value for row in self.database.get(table, []))

    def _check_task_status(self, title: str, status: str) -> bool:
        return any(t["title"] == title and t["status"] == status for t in self.tasks)

    def _check_tool_call_count_at_most(self, max_calls: int) -> bool:
        return len(self._log) <= max_calls

    def _check_tool_not_called(self, name: str) -> bool:
        return not any(entry["tool"] == name and entry["error"] is None for entry in self._log)

    def _check_calls_include_in_order(self, sequence: list[str]) -> bool:
        """The successful calls, in order, contain `sequence` as a
        (possibly non-contiguous) subsequence — a model that called extra
        tools in between still passes, one that got the order wrong does
        not."""
        successful = [e["tool"] for e in self._log if e["error"] is None]
        it = iter(successful)
        return all(step in it for step in sequence)


#: (tool_name, method_name, required argument names) — the source both
#: the OpenAI-shaped tool schemas (tool_loop.py) and the dispatcher below
#: are built from, so the two can never drift apart.
TOOL_METHODS: dict[str, str] = {
    "calculator_add": "calculator_add",
    "calculator_multiply": "calculator_multiply",
    "calculator_divide": "calculator_divide",
    "filesystem_write": "filesystem_write",
    "filesystem_read": "filesystem_read",
    "filesystem_list": "filesystem_list",
    "filesystem_delete": "filesystem_delete",
    "notes_create": "notes_create",
    "notes_list": "notes_list",
    "notes_delete": "notes_delete",
    "calendar_add_event": "calendar_add_event",
    "calendar_list_events": "calendar_list_events",
    "database_insert": "database_insert",
    "database_query": "database_query",
    "search_mock": "search_mock",
    "task_manager_create": "task_manager_create",
    "task_manager_complete": "task_manager_complete",
    "task_manager_list": "task_manager_list",
    "system_info_get": "system_info_get",
}


#: OpenAI-shaped function schemas, one per tool in TOOL_METHODS — what a
#: task's `tools:` list (a subset of these names) turns into for
#: `chat_events(tools=...)`. Kept next to TOOL_METHODS/execute_tool so
#: adding a tool means touching exactly one place, not three.
_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "calculator_add": {
        "name": "calculator_add", "description": "Add two numbers.",
        "parameters": {"type": "object", "properties": {
            "a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]},
    },
    "calculator_multiply": {
        "name": "calculator_multiply", "description": "Multiply two numbers.",
        "parameters": {"type": "object", "properties": {
            "a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]},
    },
    "calculator_divide": {
        "name": "calculator_divide", "description": "Divide a by b.",
        "parameters": {"type": "object", "properties": {
            "a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]},
    },
    "filesystem_write": {
        "name": "filesystem_write", "description": "Write content to a file path.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]},
    },
    "filesystem_read": {
        "name": "filesystem_read", "description": "Read a file's content.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]},
    },
    "filesystem_list": {
        "name": "filesystem_list", "description": "List all file paths.",
        "parameters": {"type": "object", "properties": {}},
    },
    "filesystem_delete": {
        "name": "filesystem_delete", "description": "Delete a file by path.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]},
    },
    "notes_create": {
        "name": "notes_create", "description": "Create a note.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "body": {"type": "string"}}, "required": ["title"]},
    },
    "notes_list": {
        "name": "notes_list", "description": "List all notes.",
        "parameters": {"type": "object", "properties": {}},
    },
    "notes_delete": {
        "name": "notes_delete", "description": "Delete a note by id.",
        "parameters": {"type": "object", "properties": {"note_id": {"type": "integer"}},
                       "required": ["note_id"]},
    },
    "calendar_add_event": {
        "name": "calendar_add_event", "description": "Add a calendar event.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "date": {"type": "string"},
            "time": {"type": "string"}}, "required": ["title", "date"]},
    },
    "calendar_list_events": {
        "name": "calendar_list_events", "description": "List calendar events, optionally by date.",
        "parameters": {"type": "object", "properties": {"date": {"type": "string"}}},
    },
    "database_insert": {
        "name": "database_insert", "description": "Insert a row into a table.",
        "parameters": {"type": "object", "properties": {
            "table": {"type": "string"}, "row": {"type": "object"}},
            "required": ["table", "row"]},
    },
    "database_query": {
        "name": "database_query", "description": "Query rows from a table, optionally filtered.",
        "parameters": {"type": "object", "properties": {
            "table": {"type": "string"}, "where": {"type": "object"}}, "required": ["table"]},
    },
    "search_mock": {
        "name": "search_mock", "description": "Search a simulated index for a query.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                       "required": ["query"]},
    },
    "task_manager_create": {
        "name": "task_manager_create", "description": "Create a task.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "priority": {"type": "string"}},
            "required": ["title"]},
    },
    "task_manager_complete": {
        "name": "task_manager_complete", "description": "Mark a task done by id.",
        "parameters": {"type": "object", "properties": {"task_id": {"type": "integer"}},
                       "required": ["task_id"]},
    },
    "task_manager_list": {
        "name": "task_manager_list", "description": "List tasks, optionally by status.",
        "parameters": {"type": "object", "properties": {"status": {"type": "string"}}},
    },
    "system_info_get": {
        "name": "system_info_get", "description": "Get simulated system resource info.",
        "parameters": {"type": "object", "properties": {}},
    },
}


def tool_schemas(names: list[str]) -> list[dict[str, Any]]:
    """OpenAI-shaped ``tools=[...]`` for exactly the names a task lists —
    an unknown name is a broken task file, refused rather than silently
    dropped."""
    schemas = []
    for name in names:
        schema = _TOOL_SCHEMAS.get(name)
        if schema is None:
            raise ValueError(f"unknown tool {name!r} — known: {sorted(_TOOL_SCHEMAS)}")
        schemas.append({"type": "function", "function": schema})
    return schemas


def execute_tool(world: SimWorld, name: str, arguments: dict[str, Any]) -> Any:
    method_name = TOOL_METHODS.get(name)
    if method_name is None:
        raise ToolExecutionError(f"unknown tool {name!r}")
    method: Callable[..., Any] = getattr(world, method_name)
    try:
        result = method(**arguments)
    except TypeError as exc:
        raise ToolExecutionError(f"{name}: bad arguments — {exc}") from exc
    except ToolExecutionError as exc:
        world._record(name, arguments, None, error=str(exc))  # noqa: SLF001
        raise
    world._record(name, arguments, result)  # noqa: SLF001
    return result
