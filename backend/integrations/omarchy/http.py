"""Frontend HTTP surface for native Omarchy operations."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from . import mcp
from .environment import detect_omarchy
from .health import build_omarchy_health_report
from .integration import OmarchyIntegration, bind_runtime_service as _bind_runtime_service, get_runtime_service
from .theme_colors import read_active_palette

router = APIRouter(tags=["omarchy"])


def bind_runtime_service(service: OmarchyIntegration) -> None:
    _bind_runtime_service(service)


def _health_payload() -> dict[str, Any]:
    service = get_runtime_service()
    if service is None:
        return build_omarchy_health_report(detect_omarchy()).to_dict() | {
            "runtime": {
                "status": "unbound", "ready": False, "available": False,
                "status_detail": "Omarchy integration is not bound to the runtime container.",
                "skill_registered": False, "cli_available": False,
                "shell_available": False, "skill_available": False,
            }
        }
    payload = build_omarchy_health_report(service.environment, skill_registered=service.skill_registered).to_dict()
    payload["runtime"] = service.statistics()
    return payload


@router.get("/omarchy/health", summary="Lire l'état Omarchy courant")
async def health() -> JSONResponse:
    return JSONResponse(_health_payload())


@router.get("/omarchy/capabilities", summary="Lister les capacités natives Omarchy")
async def capabilities() -> JSONResponse:
    return JSONResponse(mcp.omarchy_capabilities())


@router.get("/omarchy/config", summary="Inspecter les configurations utilisateur Omarchy")
async def config() -> JSONResponse:
    return JSONResponse(mcp.omarchy_config_inventory())


@router.get("/omarchy/config/read", summary="Lire une configuration utilisateur Omarchy autorisée")
async def config_read(path: str = "") -> JSONResponse:
    return JSONResponse(mcp.omarchy_config_read(path))


@router.get("/omarchy/config/backups", summary="Inspecter les backups d'une configuration Omarchy")
async def config_backups(path: str = "") -> JSONResponse:
    return JSONResponse(mcp.omarchy_config_backups(path))


@router.post("/omarchy/config/write", summary="Modifier une configuration utilisateur Omarchy")
async def config_write(corps: dict | None = None) -> JSONResponse:
    body = corps or {}
    return JSONResponse(mcp.omarchy_config_write(
        str(body.get("path") or ""), str(body.get("content") or ""),
        project_id=str(body.get("project_id") or "") or None,
        task_id=str(body.get("task_id") or "") or None,
    ))


@router.post("/omarchy/config/restore", summary="Restaurer un backup de configuration Omarchy")
async def config_restore(corps: dict | None = None) -> JSONResponse:
    body = corps or {}
    return JSONResponse(mcp.omarchy_config_restore(
        str(body.get("path") or ""), str(body.get("backup_path") or ""),
        project_id=str(body.get("project_id") or "") or None,
        task_id=str(body.get("task_id") or "") or None,
    ))


@router.get("/omarchy/plugins", summary="Lister les plugins Omarchy")
async def plugins() -> JSONResponse:
    return JSONResponse(mcp.omarchy_plugin_inventory())


@router.post("/omarchy/shell", summary="Exécuter une opération Omarchy Shell autorisée")
async def shell_operation(corps: dict | None = None) -> JSONResponse:
    body = corps or {}
    # §9.3 Lot C item 17 : la sortie d'une commande shell, affichée telle
    # quelle au Cockpit — masquée à l'émission.
    from backend.core.audit_log import redact

    return JSONResponse(redact(mcp.omarchy_shell_operation(
        str(body.get("operation") or ""),
        project_id=str(body.get("project_id") or "") or None,
        task_id=str(body.get("task_id") or "") or None,
    )))


@router.get("/omarchy/themes", summary="Lister les thèmes Omarchy")
async def themes() -> JSONResponse:
    from backend.api.lecture_a_part import lire_a_part

    # La liste ne change qu'à l'installation d'un thème ; chaque lecture lance un processus.
    return JSONResponse(await lire_a_part("omarchy:themes", mcp.omarchy_theme_list, garder_s=20.0))


@router.get("/omarchy/theme/current", summary="Lire le thème Omarchy actif")
async def current_theme() -> JSONResponse:
    """Lu dans le fichier d'état, comme la palette : l'affichage n'exécute rien, Aegis n'a rien à y juger."""
    service = get_runtime_service()
    palette = read_active_palette(service.environment if service is not None else detect_omarchy())
    return JSONResponse({"theme": palette.theme, "executed": False, "exit_code": None, "verdict": "allow",
                         "reason": "Lu dans l'état d'Omarchy, sans commande."})


@router.get("/omarchy/theme/colors", summary="Lire la palette du thème Omarchy actif")
def theme_colors() -> JSONResponse:
    """Le fichier d'état d'Omarchy, sans commande.

    2026-12-23 : cette route demandait d'abord `omarchy theme current`. Relue par le cockpit toutes les 20 s, elle
    lançait deux processus et laissait une demande et une réponse d'Aegis à chaque fois : 719 000 des 857 000
    messages de la base (340 Mo sur 431). Le nom et la palette sont dans deux fichiers, Aegis n'a rien à y juger."""
    service = get_runtime_service()
    environment = service.environment if service is not None else detect_omarchy()
    return JSONResponse(read_active_palette(environment).to_dict())


@router.post("/omarchy/theme/set", summary="Demander un changement de thème Omarchy")
async def set_theme(corps: dict | None = None) -> JSONResponse:
    name = str((corps or {}).get("name") or "")
    return JSONResponse(mcp.omarchy_theme_set(name))
