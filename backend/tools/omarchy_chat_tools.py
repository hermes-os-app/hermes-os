"""Donner à l'Assistant l'accès à Omarchy — thème, configuration, plugins,
Shell IPC — depuis le chat, sans dépendre d'un workspace lié (2026-09-19).

## Pourquoi ce n'est pas la même barrière que `workspace_chat_tools`

Les outils de workspace sont confinés à `project_root` par construction :
sans dossier lié, il n'y a rien à quoi les résoudre. Omarchy n'est pas un
projet — c'est le bureau de la machine elle-même, et l'opérateur doit
pouvoir en changer le thème ou relire sa configuration Hyprland que
l'Assistant travaille sur un dossier ou non. Ce module est donc offert
**inconditionnellement** dans `_conversation_tools()`, jamais gated sur
`project_root is not None`.

## Ce que ce module ne fait pas

Il ne réimplémente aucune logique : chaque fonction ci-dessous est un
adaptateur mince sur `backend/integrations/omarchy/mcp.py`, la même
surface que la route HTTP `/api/v1/omarchy/*` et que le Center frontend
appellent déjà. La gouvernance (Aegis, sauvegarde + vérification SHA-256,
lecture après écriture) vit là-bas, pas ici.

Il n'ajoute donc **aucune** capacité nouvelle : `omarchy.config.write` ne
touche que les neuf fichiers listés dans `CONFIG_PATHS`
(`backend/integrations/omarchy/config.py`), et `omarchy.plugins.inspect`
est strictement une lecture — installer un *nouveau* plugin n'est pas une
opération que l'intégration native expose aujourd'hui. L'étendre est un
choix délibéré à faire séparément, pas quelque chose que ce fichier décide
seul.
"""
from __future__ import annotations

import json
from typing import Any


def _outil(nom: str, description: str, parametres: dict[str, str],
           requis: list[str] | None = None) -> dict[str, Any]:
    """Même forme que `workspace_chat_tools._outil` — Ollama/OpenAI."""
    return {
        "type": "function",
        "function": {
            "name": nom,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    nom_param: {"type": "string", "description": desc}
                    for nom_param, desc in parametres.items()
                },
                "required": list(parametres) if requis is None else requis,
            },
        },
    }


def omarchy_tool_schemas() -> list[dict[str, Any]]:
    return [
        _outil(
            "omarchy_health",
            "Check whether the native Omarchy integration is installed, bound "
            "and ready — call this first if any other omarchy_* tool fails "
            "unexpectedly.",
            {},
        ),
        _outil(
            "omarchy_theme_list",
            "List the themes installed by Omarchy. Read-only.",
            {},
        ),
        _outil(
            "omarchy_theme_current",
            "Read the currently active Omarchy theme. Read-only.",
            {},
        ),
        _outil(
            "omarchy_theme_colors",
            "Read the resolved color palette of the currently active Omarchy "
            "theme. Read-only.",
            {},
        ),
        _outil(
            "omarchy_theme_set",
            "Change the active Omarchy desktop theme. The result reports "
            "whether the change was independently verified by reading the "
            "theme back — never assume it worked just because you called this.",
            {"name": "Exact theme name, as returned by omarchy_theme_list."},
        ),
        _outil(
            "omarchy_config_inventory",
            "List the documented, user-editable Omarchy/Hyprland "
            "configuration files this integration governs (hyprland.lua, "
            "bindings.lua, monitors.lua, input.lua, looknfeel.lua, "
            "autostart.lua, omarchy shell.json/shell.toml, .XCompose), with "
            "their existence, size and hash. Read-only — call this before "
            "omarchy_config_read to see what paths are actually available.",
            {},
        ),
        _outil(
            "omarchy_config_read",
            "Read one documented Omarchy configuration file's full contents. "
            "Read-only.",
            {"relative_path": "One of the paths returned by omarchy_config_inventory, "
                               "e.g. \".config/hypr/hyprland.lua\"."},
        ),
        _outil(
            "omarchy_config_backups",
            "List timestamped backups Hermes OS has kept for one documented "
            "Omarchy configuration file. Read-only.",
            {"relative_path": "One of the paths returned by omarchy_config_inventory."},
        ),
        _outil(
            "omarchy_config_write",
            "Replace a documented Omarchy configuration file's full contents. "
            "A backup is taken first and the write is verified by reading the "
            "file back — the result tells you whether that verification "
            "actually passed, never assume it from having called this. "
            "Requires human validation before it takes effect.",
            {"relative_path": "One of the paths returned by omarchy_config_inventory.",
             "content": "The full new content of the file."},
        ),
        _outil(
            "omarchy_config_restore",
            "Restore one exact backup of a documented Omarchy configuration "
            "file, verified by reading the restored content back. Requires "
            "human validation before it takes effect.",
            {"relative_path": "One of the paths returned by omarchy_config_inventory.",
             "backup_path": "One exact backup path returned by omarchy_config_backups "
                             "for that same file."},
        ),
        _outil(
            "omarchy_plugin_inventory",
            "List installed Omarchy shell plugins and their metadata. "
            "Read-only. Call this before and after omarchy_plugin_install to "
            "confirm what actually changed.",
            {},
        ),
        _outil(
            "omarchy_plugin_install",
            "Install a new Omarchy shell plugin by cloning a git repository "
            "URL (the real `omarchy plugin add` command). Verified by "
            "comparing the plugin directory listing before and after — the "
            "result tells you whether a new plugin actually appeared, never "
            "assume it worked just because the command exited 0. Requires "
            "human validation before it takes effect.",
            {"git_url": "Git URL of the plugin repository, e.g. "
                        "\"https://github.com/acme/omarchy-weather.git\".",
             "enable": "Pass \"true\" to also enable the plugin immediately "
                       "after installing it; omit or pass \"false\" to only "
                       "install it."},
            requis=["git_url"],
        ),
        _outil(
            "omarchy_plugin_file_list",
            "List every file inside one already-installed plugin's "
            "directory (a plugin is a directory tree — manifest.json, "
            "*.qml, *.js, subfolders — not a single file). Call this before "
            "omarchy_plugin_file_read/write to see what paths actually "
            "exist. Read-only.",
            {"plugin_id": "Plugin directory name, as returned by "
                          "omarchy_plugin_inventory, e.g. \"exemple.notifications\"."},
        ),
        _outil(
            "omarchy_plugin_file_read",
            "Read one file's full contents from inside an already-installed "
            "plugin's directory. Read-only.",
            {"relative_path": "Path relative to the plugins directory, e.g. "
                               "\"exemple.notifications/components/NotificationCard.qml\", "
                               "as returned by omarchy_plugin_file_list."},
        ),
        _outil(
            "omarchy_plugin_file_write",
            "Replace one file's full contents inside an already-installed "
            "plugin's directory. A backup is taken first and the write is "
            "verified by reading the file back — the result tells you "
            "whether that verification actually passed, never assume it "
            "worked just because you called this. Refused if the plugin "
            "directory itself does not exist — install it first with "
            "omarchy_plugin_install. Requires human validation before it "
            "takes effect.",
            {"relative_path": "Path relative to the plugins directory, as "
                               "returned by omarchy_plugin_file_list.",
             "content": "The full new content of the file."},
        ),
        _outil(
            "omarchy_hook_list",
            "List Omarchy lifecycle hook scripts — shell scripts Omarchy "
            "runs itself on desktop events (post-boot, theme-set, "
            "battery-low, ...). Leave event_dir empty to list every "
            "category and every script; pass one to list only that "
            "category. Read-only.",
            {"event_dir": "Optional hook category, e.g. \"post-boot.d\". "
                          "Leave empty to list everything."},
            requis=[],
        ),
        _outil(
            "omarchy_hook_read",
            "Read one Omarchy hook script's full contents. Read-only.",
            {"relative_path": "Path relative to the hooks directory, e.g. "
                               "\"post-boot.d/weather.sample\", as returned "
                               "by omarchy_hook_list."},
        ),
        _outil(
            "omarchy_hook_write",
            "Replace one Omarchy hook script's full contents. A backup is "
            "taken first and the write is verified by reading the file "
            "back. Refused if the event category directory does not exist "
            "— this tool edits or adds a script inside a category Omarchy "
            "already recognizes, it does not invent new categories. "
            "Requires human validation before it takes effect.",
            {"relative_path": "Path relative to the hooks directory, as "
                               "returned by omarchy_hook_list.",
             "content": "The full new content of the script."},
        ),
        _outil(
            "omarchy_layout",
            "START HERE for any Omarchy change: where Omarchy files really are "
            "on this machine (package root, user config files, user and "
            "built-in plugins, hook events) and which tool reads or writes "
            "each. Read-only.",
            {},
        ),
        _outil(
            "omarchy_reference_list",
            "List a directory of the Omarchy package (/usr/share/omarchy, "
            "read-only): defaults, stock themes, built-in plugin sources.",
            {"relative_dir": "Relative to /usr/share/omarchy, e.g. \"shell/plugins/bar\"; "
                             "empty for the root."}, [],
        ),
        _outil(
            "omarchy_reference_read",
            "Read one file of the Omarchy package (/usr/share/omarchy, "
            "read-only) — defaults to copy from, never to edit.",
            {"relative_path": "Relative to /usr/share/omarchy, e.g. \"default/hypr/bindings.lua\"."},
        ),
        _outil(
            "omarchy_plugin_clone",
            "Copy a built-in Omarchy shell plugin (e.g. \"omarchy.clock\") into "
            "~/.config/omarchy/plugins so it can be edited — the only "
            "supported way to customize a built-in plugin. Requires human "
            "validation.",
            {"plugin_id": "Built-in plugin id, e.g. \"omarchy.workspaces\"."},
        ),
        _outil(
            "omarchy_shell_operation",
            "Run one allowlisted Omarchy Shell IPC operation: \"ping\" "
            "(read-only health check), \"rescan_plugins\" (ask Omarchy Shell "
            "to pick up plugins dropped into its plugin directory), "
            "\"reload_config\" (reload Hyprland/shell configuration), or "
            "\"apply_theme\" (re-apply the currently active theme state). The "
            "three mutating ones require human validation and are verified by "
            "a read-back after running.",
            {"operation": "One of: ping, rescan_plugins, reload_config, apply_theme."},
        ),
    ]


def _rendre_json(titre: str, resultat: dict[str, Any]) -> str:
    """Rendu générique : le modèle lit du JSON sans effort, et les champs
    varient trop d'une opération à l'autre (mutation/verification imbriqués
    pour un thème, sha256/backup pour une config) pour un gabarit unique
    sans en perdre en route."""
    return f"{titre} :\n{json.dumps(resultat, ensure_ascii=False, indent=2)}"


async def execute_omarchy_tool(
    name: str, arguments: dict[str, Any], *, project_id: str = "",
    annoncer: Any = None, annule: Any = None,
) -> str:
    """Adaptateur mince sur `backend.integrations.omarchy.mcp` — même
    fonctions que la route HTTP `/api/v1/omarchy/*` et le Center frontend.
    Aucune logique de gouvernance ici : Aegis, sauvegarde et vérification
    par lecture vivent déjà là-bas (`config.py`, `shell.py`, `theme.py`).
    """
    import asyncio

    from backend.integrations.omarchy import agent as omarchy_agent
    from backend.integrations.omarchy import mcp as omarchy_mcp

    # Une écriture Omarchy demande l'opérateur à chaque fois (2026-10-08) :
    # la demande s'annonce dans le tour, l'outil attend dans un fil — la
    # boucle reste libre — et reprend l'écriture exacte qui a été accordée.
    porte = None
    if annoncer is not None:
        import threading

        from backend.security.annonce_accord import AegisQuiAttend

        def porte(aegis: Any) -> Any:
            return AegisQuiAttend(aegis, annoncer, annule or threading.Event())

    if name == "omarchy_layout":
        return _rendre_json("Carte Omarchy", omarchy_agent.omarchy_layout())

    if name == "omarchy_reference_list":
        dossier = str(arguments.get("relative_dir", "")).strip()
        return _rendre_json(f"Paquet Omarchy {dossier or '/'}",
                             omarchy_agent.omarchy_reference_list(dossier))

    if name == "omarchy_reference_read":
        chemin = str(arguments.get("relative_path", "")).strip()
        if not chemin:
            return "Aucun chemin fourni — rien n'a été lu."
        return _rendre_json(f"Paquet Omarchy {chemin!r}",
                             omarchy_agent.omarchy_reference_read(chemin))

    if name == "omarchy_plugin_clone":
        plugin_id = str(arguments.get("plugin_id", "")).strip()
        return _rendre_json(f"Clonage du plugin {plugin_id!r}",
                             await omarchy_agent.omarchy_plugin_clone(plugin_id))

    if name == "omarchy_health":
        return _rendre_json("État Omarchy", omarchy_mcp.omarchy_health())

    if name == "omarchy_theme_list":
        return _rendre_json("Thèmes installés", omarchy_mcp.omarchy_theme_list())

    if name == "omarchy_theme_current":
        return _rendre_json("Thème actif", omarchy_mcp.omarchy_theme_current())

    if name == "omarchy_theme_colors":
        from backend.integrations.omarchy.environment import detect_omarchy
        from backend.integrations.omarchy.integration import get_runtime_service
        from backend.integrations.omarchy.theme_colors import read_active_palette

        courant = omarchy_mcp.omarchy_theme_current()
        theme = str(courant.get("theme") or "").strip()
        service = get_runtime_service()
        environment = service.environment if service is not None else detect_omarchy()
        palette = read_active_palette(environment, theme)
        return _rendre_json(f"Palette du thème {theme!r}", palette.to_dict())

    if name == "omarchy_theme_set":
        nom = str(arguments.get("name", "")).strip()
        if not nom:
            return "Aucun nom de thème fourni — rien n'a été changé."
        return _rendre_json(f"Changement de thème vers {nom!r}",
                             omarchy_mcp.omarchy_theme_set(nom))

    if name == "omarchy_config_inventory":
        return _rendre_json("Configurations Omarchy connues",
                             omarchy_mcp.omarchy_config_inventory())

    if name == "omarchy_config_read":
        chemin = str(arguments.get("relative_path", "")).strip()
        if not chemin:
            return "Aucun chemin fourni — rien n'a été lu."
        return _rendre_json(f"Contenu de {chemin!r}",
                             omarchy_mcp.omarchy_config_read(chemin))

    if name == "omarchy_config_backups":
        chemin = str(arguments.get("relative_path", "")).strip()
        if not chemin:
            return "Aucun chemin fourni — rien n'a été listé."
        return _rendre_json(f"Sauvegardes de {chemin!r}",
                             omarchy_mcp.omarchy_config_backups(chemin))

    if name == "omarchy_config_write":
        chemin = str(arguments.get("relative_path", "")).strip()
        contenu = arguments.get("content")
        if not chemin or contenu is None:
            return "Chemin ou contenu manquant — rien n'a été écrit."
        return _rendre_json(
            f"Écriture de {chemin!r}",
            await asyncio.to_thread(omarchy_mcp.omarchy_config_write, chemin, str(contenu),
                                    project_id=project_id or None, porte=porte))

    if name == "omarchy_config_restore":
        chemin = str(arguments.get("relative_path", "")).strip()
        sauvegarde = str(arguments.get("backup_path", "")).strip()
        if not chemin or not sauvegarde:
            return "Chemin ou sauvegarde manquant — rien n'a été restauré."
        return _rendre_json(
            f"Restauration de {chemin!r} depuis {sauvegarde!r}",
            omarchy_mcp.omarchy_config_restore(chemin, sauvegarde, project_id=project_id or None))

    if name == "omarchy_plugin_inventory":
        return _rendre_json("Plugins Omarchy installés",
                             omarchy_mcp.omarchy_plugin_inventory())

    if name == "omarchy_plugin_install":
        git_url = str(arguments.get("git_url", "")).strip()
        if not git_url:
            return "Aucune URL git fournie — rien n'a été installé."
        activer = str(arguments.get("enable", "")).strip().lower() in (
            "1", "true", "yes", "on")
        return _rendre_json(
            f"Installation du plugin depuis {git_url!r}",
            omarchy_mcp.omarchy_plugin_install(
                git_url, enable=activer, project_id=project_id or None))

    if name == "omarchy_plugin_file_list":
        plugin_id = str(arguments.get("plugin_id", "")).strip()
        if not plugin_id:
            return "Aucun identifiant de plugin fourni — rien n'a été listé."
        return _rendre_json(f"Fichiers du plugin {plugin_id!r}",
                             omarchy_mcp.omarchy_plugin_file_list(plugin_id))

    if name == "omarchy_plugin_file_read":
        chemin = str(arguments.get("relative_path", "")).strip()
        if not chemin:
            return "Aucun chemin fourni — rien n'a été lu."
        return _rendre_json(f"Contenu de {chemin!r}",
                             omarchy_mcp.omarchy_plugin_file_read(chemin))

    if name == "omarchy_plugin_file_write":
        chemin = str(arguments.get("relative_path", "")).strip()
        contenu = arguments.get("content")
        if not chemin or contenu is None:
            return "Chemin ou contenu manquant — rien n'a été écrit."
        return _rendre_json(
            f"Écriture de {chemin!r}",
            await asyncio.to_thread(omarchy_mcp.omarchy_plugin_file_write, chemin, str(contenu),
                                    project_id=project_id or None, porte=porte))

    if name == "omarchy_hook_list":
        event_dir = str(arguments.get("event_dir", "")).strip()
        return _rendre_json(
            f"Hooks Omarchy{f' ({event_dir!r})' if event_dir else ''}",
            omarchy_mcp.omarchy_hook_list(event_dir))

    if name == "omarchy_hook_read":
        chemin = str(arguments.get("relative_path", "")).strip()
        if not chemin:
            return "Aucun chemin fourni — rien n'a été lu."
        return _rendre_json(f"Contenu de {chemin!r}",
                             omarchy_mcp.omarchy_hook_read(chemin))

    if name == "omarchy_hook_write":
        chemin = str(arguments.get("relative_path", "")).strip()
        contenu = arguments.get("content")
        if not chemin or contenu is None:
            return "Chemin ou contenu manquant — rien n'a été écrit."
        return _rendre_json(
            f"Écriture de {chemin!r}",
            await asyncio.to_thread(omarchy_mcp.omarchy_hook_write, chemin, str(contenu),
                                    project_id=project_id or None, porte=porte))

    if name == "omarchy_shell_operation":
        operation = str(arguments.get("operation", "")).strip()
        if not operation:
            return "Aucune opération fournie — rien n'a été exécuté."
        return _rendre_json(
            f"Opération Omarchy Shell {operation!r}",
            omarchy_mcp.omarchy_shell_operation(operation, project_id=project_id or None))

    return f"Unknown tool {name!r} — nothing executed."
