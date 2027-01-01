"""MCP-facing adapters for the native Omarchy integration."""

from typing import Any

from .capabilities import capability_manifest
from .config import (
    backup_inventory, config_inventory, hook_file_list, hook_file_read,
    hook_file_write, plugin_file_list, plugin_file_read, plugin_file_write,
    plugin_inventory, read_config, restore_config, write_config,
)
from .environment import OmarchyEnvironment, detect_omarchy
from .health import OmarchyHealthReport, build_omarchy_health_report
from .integration import OmarchyIntegration, get_runtime_service
from .theme import OmarchyThemeOperations, OmarchyThemeResult, normalize_theme_output


def omarchy_health() -> dict[str, Any]:
    service = get_runtime_service()
    if service is None:
        report = build_omarchy_health_report_from_unbound().to_dict()
        report["runtime"] = {
            "status": "unbound", "ready": False, "available": report["cli_available"],
            "status_detail": "Omarchy runtime service is not bound to the composition container.",
            "skill_registered": False, "cli_available": report["cli_available"],
            "shell_available": bool((report.get("runtime") or {}).get("shell_available", False)),
            "skill_available": report["skill_available"],
        }
        return report
    report = build_omarchy_health_report(service.environment, skill_registered=service.skill_registered).to_dict()
    report["runtime"] = service.statistics()
    return report


def build_omarchy_health_report_from_unbound() -> OmarchyHealthReport:
    return build_omarchy_health_report(detect_omarchy())


def omarchy_capabilities() -> dict[str, Any]:
    return {"capabilities": list(capability_manifest())}


def omarchy_config_inventory() -> dict[str, Any]:
    return config_inventory()


def omarchy_config_read(relative_path: str) -> dict[str, object]:
    return read_config(relative_path)


def omarchy_config_backups(relative_path: str) -> dict[str, object]:
    return backup_inventory(relative_path)


def omarchy_config_write(
    relative_path: str,
    content: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
    porte: Any = None,
) -> dict[str, Any]:
    """`porte` (interne, jamais exposé par MCP) enveloppe Aegis — une
    `AegisQuiAttend` pour qu'une écriture attende l'opérateur puis reprenne
    (`omarchy_agent`, chat). Sans elle, la demande est rendue avec son
    `approval_id` : le Cockpit ne se bloque pas quatre minutes."""
    service = get_runtime_service()
    if service is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}
    aegis = porte(service.command_executor.aegis) if porte else service.command_executor.aegis
    return write_config(relative_path, content, aegis, project_id=project_id, task_id=task_id)


def omarchy_config_restore(
    relative_path: str,
    backup_path: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    service = get_runtime_service()
    if service is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container.", "backup_path": backup_path, "observed_sha256": None}
    return restore_config(
        relative_path,
        backup_path,
        service.command_executor.aegis,
        project_id=project_id,
        task_id=task_id,
    )


def omarchy_plugin_inventory() -> dict[str, Any]:
    return plugin_inventory()


def omarchy_plugin_file_list(plugin_id: str) -> dict[str, Any]:
    return plugin_file_list(plugin_id)


def omarchy_plugin_file_read(relative_path: str) -> dict[str, Any]:
    return plugin_file_read(relative_path)


def omarchy_plugin_file_write(
    relative_path: str,
    content: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
    porte: Any = None,
) -> dict[str, Any]:
    service = get_runtime_service()
    if service is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}
    aegis = porte(service.command_executor.aegis) if porte else service.command_executor.aegis
    return plugin_file_write(relative_path, content, aegis,
                              project_id=project_id, task_id=task_id)


def omarchy_plugin_install(
    git_url: str,
    *,
    enable: bool = False,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Install a new Omarchy shell plugin from a git URL (2026-09-19).

    Wraps the real, first-party `omarchy plugin add <git-url> [--enable]
    --yes` (measured on this machine: `/usr/share/omarchy/bin/omarchy-plugin-add`,
    aliased as `omarchy plugin install`) through the same
    `OmarchyCommandExecutor` every other native command goes through — Aegis
    evaluates it as `system_command` before anything runs, exactly like
    `omarchy theme set` or a raw `omarchy_shell_operation` mutation. Nothing
    here is a new trust boundary, only a new argument list.

    Verified by comparing the plugin directory listing before and after,
    the same honesty rule as every other mutation in this module: a plugin
    clone can exit 0 while still failing manifest validation and never
    actually registering, so the exit code alone would lie.
    """
    service = get_runtime_service()
    if service is None:
        return {"git_url": git_url, "executed": False, "verified": False,
                 "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}

    avant = {p["name"] for p in plugin_inventory().get("plugins", [])}

    def _vu_apres(_resultat: object) -> tuple[bool, str]:
        apres = {p["name"] for p in plugin_inventory().get("plugins", [])}
        nouveaux = sorted(apres - avant)
        if nouveaux:
            return True, f"New plugin director{'y' if len(nouveaux) == 1 else 'ies'}: {', '.join(nouveaux)}"
        return False, "No new plugin directory appeared after the command ran."

    argv = ["plugin", "add", git_url]
    if enable:
        argv.append("--enable")
    argv.append("--yes")

    resultat = service.command_executor.execute(
        tuple(argv), project_id=project_id, task_id=task_id,
        timeout_seconds=90.0, verifier=_vu_apres)
    return {
        "git_url": git_url, "executed": resultat.executed, "verified": resultat.verified,
        "verdict": resultat.verdict, "exit_code": resultat.exit_code,
        "stdout": resultat.stdout, "stderr": resultat.stderr,
        "verification_detail": resultat.verification_detail, "reason": resultat.reason,
    }


def omarchy_hook_list(event_dir: str = "") -> dict[str, Any]:
    return hook_file_list(event_dir)


def omarchy_hook_read(relative_path: str) -> dict[str, Any]:
    return hook_file_read(relative_path)


def omarchy_hook_write(
    relative_path: str,
    content: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
    porte: Any = None,
) -> dict[str, Any]:
    service = get_runtime_service()
    if service is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}
    aegis = porte(service.command_executor.aegis) if porte else service.command_executor.aegis
    return hook_file_write(relative_path, content, aegis,
                            project_id=project_id, task_id=task_id)


def omarchy_shell_operation(
    operation: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Execute one allowlisted Omarchy Shell IPC operation through Aegis."""
    service = get_runtime_service()
    if service is None:
        return {"executed": False, "verified": False, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}
    result = service.shell.execute(operation, project_id=project_id, task_id=task_id)
    return {
        "operation": operation, "executed": result.executed, "verified": result.verified,
        "verdict": result.verdict, "exit_code": result.exit_code,
        "stdout": result.stdout, "stderr": result.stderr, "reason": result.reason,
    }


def _theme_operations() -> OmarchyThemeOperations | None:
    service: OmarchyIntegration | None = get_runtime_service()
    return None if service is None else service.theme


def omarchy_theme_list() -> dict[str, Any]:
    operations = _theme_operations()
    if operations is None:
        return _unbound_result()
    result = operations.list_themes()
    return {"themes": [line.strip() for line in result.stdout.splitlines() if line.strip()], "executed": result.executed, "exit_code": result.exit_code, "verdict": result.verdict, "reason": result.reason}


def omarchy_theme_current() -> dict[str, Any]:
    operations = _theme_operations()
    if operations is None:
        return _unbound_result()
    result = operations.current_theme()
    return {"theme": normalize_theme_output(result.stdout), "executed": result.executed, "exit_code": result.exit_code, "verdict": result.verdict, "reason": result.reason}


def omarchy_theme_set(name: str) -> dict[str, Any]:
    operations = _theme_operations()
    if operations is None:
        return {"name": name.strip() or None, "executed": False, "verified": False, "reason": "Omarchy integration is not bound to the runtime container.", "mutation": {"exit_code": None, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}, "verification": None}
    return _theme_result_to_dict(operations.set_theme(name))


def _theme_result_to_dict(result: OmarchyThemeResult) -> dict[str, Any]:
    verification = result.verification
    return {
        "name": result.name, "executed": result.executed, "verified": result.verified, "reason": result.reason,
        "mutation": {"exit_code": result.command.exit_code, "verdict": result.command.verdict, "reason": result.command.reason},
        "verification": None if verification is None else {
            "executed": verification.executed, "exit_code": verification.exit_code,
            "verdict": verification.verdict, "verified": verification.verified,
            "detail": verification.verification_detail,
        },
    }


def _unbound_result() -> dict[str, Any]:
    return {"themes": [], "executed": False, "exit_code": None, "verdict": "deny", "reason": "Omarchy integration is not bound to the runtime container."}
