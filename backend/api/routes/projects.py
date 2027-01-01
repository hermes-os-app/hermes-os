"""Project endpoints — foundation for multi-project support (not part
of the original cahier des charges; see backend/projects/project_manager.py
for why). Wraps ProjectStore, mirroring /tasks's shape.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.projects.project_manager import InvalidProjectStatusError, Project
from backend.projects.store import get_project_store

router = APIRouter()


class ProjectCreateRequest(BaseModel):
    name: str
    description: str = ""
    root_path: str | None = None
    # Independent of root_path — both can be set together (a local
    # checkout AND its remote), never one-or-the-other. Mirrors Mission's
    # existing local_path/repository/branch binding (HOS-068).
    repository: str | None = None
    branch: str | None = None
    tags: list[str] = []
    #: « code » ou « documentaire » (sans dossier) ; déduit si absent.
    kind: str | None = None
    instructions: str | None = None


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    root_path: str | None = None
    repository: str | None = None
    branch: str | None = None
    status: str | None = None
    tags: list[str] | None = None
    kind: str | None = None
    instructions: str | None = None


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str
    root_path: str | None
    repository: str | None
    branch: str | None
    status: str
    validation_status: str | None
    validated_accessible: bool | None
    validated_readable: bool | None
    validated_writable: bool | None
    validation_detail: str | None
    validated_at: str | None
    tags: list[str]
    kind: str
    instructions: str
    terminal_mode: str = "isole"
    autonomie: str | None = None
    created_at: str
    updated_at: str


def _to_response(project: Project) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        root_path=project.root_path,
        repository=project.repository,
        branch=project.branch,
        status=project.status,
        validation_status=project.validation_status,
        validated_accessible=project.validated_accessible,
        validated_readable=project.validated_readable,
        validated_writable=project.validated_writable,
        validation_detail=project.validation_detail,
        validated_at=project.validated_at.isoformat() if project.validated_at else None,
        tags=project.tags_list,
        kind=project.type_effectif,
        instructions=project.instructions or "",
        terminal_mode=project.terminal_effectif,
        autonomie=project.autonomie_effective,
        created_at=project.created_at.isoformat(),
        updated_at=project.updated_at.isoformat(),
    )


class TerminalModeRequest(BaseModel):
    mode: str
    #: Pour `local_aegis`, le nom exact du projet, tapé par l'opérateur : on
    #: n'ôte pas l'isolation d'un projet d'un clic distrait.
    confirmation: str = ""


@router.post("/projects/{project_id}/terminal-mode")
async def set_terminal_mode(project_id: str, request: TerminalModeRequest) -> ProjectResponse:
    """Le terminal de l'agent pour ce projet : `isole` (défaut) ou `local_aegis`.

    `local_aegis` retire l'isolation Docker : le terminal tourne sur la machine,
    chaque commande passe par Aegis et attend un humain (`system_command` est à
    validation obligatoire, même en autonomie `full`). Jamais pour une routine."""
    from backend.projects.project_manager import MODE_TERMINAL_DEFAUT, ModeTerminalInvalide

    store = get_project_store()
    projet = store.get(project_id)
    if projet is None:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found")
    if request.mode != MODE_TERMINAL_DEFAUT and request.confirmation.strip() != projet.name:
        raise HTTPException(status_code=422, detail=(
            "confirmation : tapez le nom exact du projet pour lever l'isolation de son terminal"))
    try:
        modifie = store.definir_terminal(project_id, request.mode)
    except ModeTerminalInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from backend.core.event_hub import get_event_hub

    get_event_hub().publish("project.terminal_mode", {
        "project_id": project_id, "nom": projet.name, "mode": request.mode})
    return _to_response(modifie)


class AutonomieRequest(BaseModel):
    #: `low`, `medium`, `high`, ou rien pour suivre le niveau général.
    niveau: str | None = None


@router.put("/projects/{project_id}/autonomie")
async def set_autonomie(project_id: str, request: AutonomieRequest) -> ProjectResponse:
    """Ce que l'agent fait sans demander dans ce projet, quand ce n'est pas le niveau de la Garde."""
    from backend.projects.project_manager import AutonomieInvalide

    try:
        modifie = get_project_store().definir_autonomie(project_id, request.niveau)
    except AutonomieInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if modifie is None:
        raise HTTPException(status_code=404, detail="projet introuvable")
    from backend.core.event_hub import get_event_hub

    get_event_hub().publish("project.autonomie", {"project_id": project_id, "nom": modifie.name, "niveau": request.niveau or ""})
    return _to_response(modifie)


@router.post("/projects")
async def create_project(request: ProjectCreateRequest) -> ProjectResponse:
    # Idempotent sur le dossier : la fiche existante, avec sa validation,
    # plutôt qu'une seconde à revalider (voir `trouver_par_racine`).
    existant = get_project_store().trouver_par_racine(request.root_path)
    if existant is not None:
        return _to_response(existant)
    try:
        project = get_project_store().create(
            name=request.name,
            description=request.description,
            root_path=request.root_path,
            repository=request.repository,
            branch=request.branch,
            tags=request.tags,
            kind=request.kind,
            instructions=request.instructions,
        )
    except InvalidProjectStatusError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_response(project)


def _root_path_still_exists(project: Project) -> bool:
    """A-26: `ensure_for_path` creates a Project per autonomous objective
    and never removes one — measured 66 rows, 60 active+validated, most
    pointing at vanished `pytest-of-*` temp dirs. No access consequence
    (authorization revalidates its own project on use, see
    `ProjectStore.ensure_for_path`/`authorized_root`'s docstrings), but a
    user-facing list/picker (workspace-center.tsx, project-panel.tsx)
    shouldn't be filled with dead entries. Presentation-only: doesn't
    touch `validation_status`, so it can't affect Aegis's admission path,
    which reads that column directly."""
    if not project.root_path:
        return True
    return Path(project.root_path).exists()


@router.get("/projects")
async def list_projects(status: str | None = None, tag: str | None = None) -> list[ProjectResponse]:
    try:
        projects = get_project_store().list(status=status, tag=tag)
    except InvalidProjectStatusError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return [_to_response(p) for p in projects if _root_path_still_exists(p)]


@router.get("/projects/{project_id}")
async def get_project(project_id: str) -> ProjectResponse:
    project = get_project_store().get(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    return _to_response(project)


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, request: ProjectUpdateRequest) -> ProjectResponse:
    try:
        project = get_project_store().update(
            project_id,
            name=request.name,
            description=request.description,
            root_path=request.root_path,
            repository=request.repository,
            branch=request.branch,
            status=request.status,
            tags=request.tags,
            kind=request.kind,
            instructions=request.instructions,
        )
    except InvalidProjectStatusError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if project is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    return _to_response(project)


@router.post("/projects/{project_id}/validate")
async def validate_project(project_id: str) -> ProjectResponse:
    """Really probe root_path on disk (exists, is a directory, is
    readable, is writable — see project_manager.validate_project_path)
    and persist the result. Nothing here is a frontend or model claim:
    this is the only endpoint allowed to set validation_status, and
    Aegis's dynamic whitelist (agents/aegis.py) only ever trusts a
    project whose validation_status this endpoint set to "valid"."""
    project = get_project_store().validate(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    return _to_response(project)


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str) -> dict:
    deleted = get_project_store().delete(project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    return {"deleted": True, "id": project_id}


# ── Documents d'un espace projet (lot 6, 2026-10-14) ──────────────────
# Rangés par Hermes OS sous sa racine d'état, jamais dans un dossier de
# l'utilisateur : en déposer ne donne aucune permission de fichier à
# l'agent (voir backend/projects/documents.py).

class DocumentRequest(BaseModel):
    nom: str
    contenu: str


@router.get("/projects/{project_id}/documents")
async def list_documents(project_id: str) -> dict:
    from backend.projects import documents

    if get_project_store().get(project_id) is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    return {"documents": documents.lister(project_id)}


@router.post("/projects/{project_id}/documents")
async def add_document(project_id: str, request: DocumentRequest) -> dict:
    from backend.projects import documents

    if get_project_store().get(project_id) is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    try:
        return {"document": documents.ajouter(project_id, request.nom, request.contenu.encode("utf-8"))}
    except documents.DocumentRefuse as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/projects/{project_id}/documents/{document_id}")
async def delete_document(project_id: str, document_id: str) -> dict:
    from backend.projects import documents

    if not documents.supprimer(project_id, document_id):
        raise HTTPException(status_code=404, detail=f"No document {document_id!r}")
    return {"deleted": True, "id": document_id}


@router.get("/projects/{project_id}/contexte")
async def project_context(project_id: str) -> dict:
    """Ce qu'une conversation liée recevra de ce projet, avant tout envoi :
    le même calcul que l'injection, rapport compris."""
    from backend.projects.contexte import contexte_projet

    if get_project_store().get(project_id) is None:
        raise HTTPException(status_code=404, detail=f"No project {project_id!r}")
    texte, rapport = contexte_projet(project_id)
    return {"texte": texte, "rapport": rapport}
