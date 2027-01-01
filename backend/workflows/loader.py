"""Loads/saves workflow definitions as YAML files (cahier des charges
§15: "défini en YAML"). Mirrors config.py's loader pattern but for
user-editable files meant to be created/imported/saved at runtime (via
POST /workflows), not just read once at app startup.

Two roots, split by **who wrote the file** (A-5): `workflows_dir` is
shipped, git-tracked content (`data/workflows/*.yaml`) an update
replaces; `user_workflows_dir` is what `save_workflow()` actually writes
to, under the preserved state root, so it survives an update and can
never `unlink()` a file git tracks.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from backend.core.config import get_settings
from backend.workflows.schema import WorkflowDefinition


def _shipped_dir() -> Path:
    path = Path(get_settings().workflows_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _user_dir() -> Path:
    path = Path(get_settings().user_workflows_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path_for(workflow_id: str) -> Path:
    """Where a workflow is read from: the user's own copy if one exists,
    else the shipped example of the same id."""
    user_path = _user_dir() / f"{workflow_id}.yaml"
    if user_path.exists():
        return user_path
    return _shipped_dir() / f"{workflow_id}.yaml"


def save_workflow(workflow: WorkflowDefinition) -> None:
    with (_user_dir() / f"{workflow.id}.yaml").open("w", encoding="utf-8") as f:
        yaml.safe_dump(workflow.to_dict(), f, sort_keys=False)


def load_workflow(workflow_id: str) -> WorkflowDefinition:
    path = _path_for(workflow_id)
    if not path.exists():
        raise FileNotFoundError(f"No workflow {workflow_id!r} at {path}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return WorkflowDefinition.from_dict(data)


def list_workflow_ids() -> list[str]:
    ids = {p.stem for p in _shipped_dir().glob("*.yaml")}
    ids |= {p.stem for p in _user_dir().glob("*.yaml")}
    return sorted(ids)


def list_workflows(*, project_id: str | None = None) -> list[WorkflowDefinition]:
    workflows = [load_workflow(workflow_id) for workflow_id in list_workflow_ids()]
    if project_id is not None:
        workflows = [w for w in workflows if w.project_id == project_id]
    return workflows


def delete_workflow(workflow_id: str) -> bool:
    """Only ever removes a user-owned file. A shipped example (no user
    copy) reports as not found rather than `unlink()`-ing tracked content."""
    path = _user_dir() / f"{workflow_id}.yaml"
    if not path.exists():
        return False
    path.unlink()
    return True
