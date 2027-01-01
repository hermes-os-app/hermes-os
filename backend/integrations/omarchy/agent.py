"""Omarchy tel que Hermes Agent peut l'atteindre (2026-10-08).

L'opérateur l'a dit : « le modèle ne sait pas où chercher les plugins ou
les fichiers racine Omarchy ». Mesuré le même jour, il ne *pouvait* pas :

* le terminal et les outils de fichiers de l'agent tournent dans un
  conteneur qui ne monte que `/workspace` (`config/hermes-agent-managed`,
  `docker_volumes: []`). `~/.config/hypr`, `~/.config/omarchy/plugins` et
  `/usr/share/omarchy` n'y existent pas ; une écriture y atterrit dans le
  vide. La compétence `omarchy` livrée par le paquet lui dit pourtant
  `cat ~/.config/hypr/…` puis « Edit » ;
* l'approbation du 2026-10-02 montre ce qu'il fait alors : il devine —
  `~/.config/omarchy/bar/scripts/llama-status.sh`, un dossier qui n'existe
  pas dans Omarchy 4 ;
* les outils MCP Omarchy n'exposaient ni les fichiers de plugin ni les
  hooks, et toute écriture tombait sur le refus dur d'Aegis (racines hors
  de `ALLOWED_PATHS`).

Ce module est la surface MCP de l'agent pour Omarchy : une **carte**
relevée sur la machine à chaque appel, la **lecture** du paquet (défauts,
thèmes, sources des plugins intégrés, compétence), et des **écritures qui
attendent l'opérateur** — `omarchy_write` demande un accord à chaque fois
(décision de l'opérateur, 2026-10-08), l'outil attend la décision puis
reprend l'écriture exacte qui a été accordée. Les fonctions de `mcp.py`
restent celles du Cockpit, qui ne doit pas se bloquer quatre minutes.

Aucune de ces fonctions n'accepte d'enveloppe d'Aegis en paramètre : tout
ce qui est ici est exposé par MCP, donc écrit par le modèle.
"""
from __future__ import annotations

import asyncio
import re
import threading
from pathlib import Path
from typing import Any

from . import mcp as _mcp
from .config import CONFIG_PATHS, HOOKS_RELATIVE, PLUGINS_RELATIVE, plugin_inventory

#: L'agent appelle un outil MCP avec un délai de 300 s (`~/.hermes/config.yaml`,
#: `mcp_servers.hermes-ollama.timeout`) : l'attente de l'opérateur doit
#: rendre la main avant, avec une réponse qui dit où en est la demande.
ATTENTE_ACCORD_S = 240.0

PAQUET = Path("/usr/share/omarchy")
MAX_LECTURE = 256 * 1024
_ID_PLUGIN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def _porte_qui_attend(aegis: Any) -> Any:
    """Aegis qui attend l'opérateur. Sans tour de chat à qui l'annoncer
    ici : le tour qui écoute la retrouve dans la file (`routes`,
    `_VeilleAccordsOmarchy`) et l'affiche."""
    from backend.security.annonce_accord import AegisQuiAttend

    return AegisQuiAttend(aegis, lambda *_: None, threading.Event(), ATTENTE_ACCORD_S)


def _apres_attente(resultat: dict[str, Any]) -> dict[str, Any]:
    """Une demande restée sans décision le dit à l'agent, avec ce qu'il
    doit faire — sans quoi il réessaie en boucle ou conclut « fait »."""
    if resultat.get("verdict") == "require_human_validation":
        resultat["next_step"] = (
            "The operator has not decided yet. Do not retry in a loop and do not "
            "claim the change was made: tell the operator the write is waiting for "
            "approval (Governance or the chat card), then stop.")
    elif resultat.get("verdict") == "deny":
        resultat["next_step"] = "Refused. Do not try another path or tool to make the same change."
    return resultat


# ── La carte ─────────────────────────────────────────────────────────────


def omarchy_layout() -> dict[str, Any]:
    """START HERE for any Omarchy change. Returns where Omarchy files really
    are on this machine and which tool reads or writes each of them.

    Your terminal and file tools run in a container that only sees
    /workspace: ~/.config/hypr, ~/.config/omarchy and /usr/share/omarchy do
    NOT exist there, and writing them from the terminal changes nothing on
    the host. Use only the omarchy_* tools for Omarchy files."""
    home = Path.home()
    plugins = plugin_inventory()
    integres = sorted(p.name for p in (PAQUET / "shell" / "plugins").iterdir()
                      if p.is_dir()) if (PAQUET / "shell" / "plugins").is_dir() else []
    hooks = sorted(p.name for p in (home / HOOKS_RELATIVE).iterdir()
                   if p.is_dir()) if (home / HOOKS_RELATIVE).is_dir() else []
    try:
        version = (PAQUET / "version").read_text(encoding="utf-8").strip()
    except OSError:
        version = "inconnue"
    return {
        "omarchy_version": version,
        "access_rule": (
            "Terminal and file tools see only /workspace (container). Omarchy lives on the "
            "host: read and write it ONLY with omarchy_* tools. Every write waits for the "
            "operator's approval, is backed up (.bak) and verified by SHA-256 read-back."),
        "package": {
            "root": str(PAQUET), "writable": False,
            "note": "Owned by the omarchy package, overwritten on update. Read it to learn defaults.",
            "read_with": "omarchy_reference_list / omarchy_reference_read (paths relative to the root)",
            "useful": {
                "default_hyprland": "default/hypr/", "default_shell_json": "config/omarchy/shell.json",
                "stock_themes": "themes/", "builtin_plugin_sources": "shell/plugins/",
                "commands_source": "bin/", "agent_skill": "default/agents/skills/omarchy/SKILL.md",
            },
        },
        "user_config": {
            "root": str(home / ".config"),
            "files": [{"path": rel, "exists": (home / rel).exists()} for rel in CONFIG_PATHS],
            "read_with": "omarchy_config_read(relative_path)",
            "write_with": "omarchy_config_write(relative_path, content)",
            "note": "Only these files are writable. Hyprland reloads on save (check with "
                    "hyprctl configerrors); terminals need `omarchy restart terminal`.",
        },
        "plugins": {
            "user_root": str(home / PLUGINS_RELATIVE),
            "installed_user_plugins": [p.get("name") for p in plugins.get("plugins", [])],
            "builtin_plugin_dirs": integres,
            "list_files": "omarchy_plugin_file_list(plugin_id)",
            "read_with": "omarchy_plugin_file_read('<plugin-id>/<file>')",
            "write_with": "omarchy_plugin_file_write('<plugin-id>/<file>', content) — existing user plugins only",
            "customize_builtin": "Never edit the package. omarchy_plugin_clone('omarchy.<name>') copies a "
                                 "built-in plugin into the user root; then edit the copy. Saved plugin "
                                 "files hot-reload.",
            "bar_layout": "~/.config/omarchy/shell.json (omarchy_config_write '.config/omarchy/shell.json')",
        },
        "hooks": {
            "root": str(home / HOOKS_RELATIVE), "event_dirs": hooks,
            "read_with": "omarchy_hook_list / omarchy_hook_read",
            "write_with": "omarchy_hook_write('<event>.d/<script>', content)",
        },
        "skill_note": "The packaged omarchy skill describes the same layout; its cat/Edit/terminal "
                      "commands do not reach the host from here — use the tools above.",
    }


# ── Le paquet, en lecture seule ─────────────────────────────────────────


def _dans_le_paquet(relative_path: str) -> Path | None:
    candidat = (relative_path or "").strip().replace("\\", "/").lstrip("/")
    if candidat.startswith("usr/share/omarchy/"):
        candidat = candidat[len("usr/share/omarchy/"):]
    chemin = (PAQUET / candidat).resolve() if candidat else PAQUET.resolve()
    racine = PAQUET.resolve()
    if chemin != racine and racine not in chemin.parents:
        return None
    return chemin


def _lecture_permise(chemin: Path) -> str:
    """Aegis, catégorie `omarchy_read` : la seule qui reçoit le paquet."""
    service = _mcp.get_runtime_service()
    if service is None:
        return "Omarchy integration is not bound to the runtime container."
    from backend.security.aegis_engine import ActionRequest, Verdict

    decision = service.command_executor.aegis.evaluate(ActionRequest(
        action_type="omarchy_read", description=f"Read Omarchy package file {chemin}",
        target_path=str(chemin), requesting_agent="omarchy"))
    return "" if decision.verdict is Verdict.ALLOW else decision.reason


def omarchy_reference_list(relative_dir: str = "") -> dict[str, Any]:
    """List a directory of the Omarchy package (/usr/share/omarchy, read-only):
    defaults, stock themes, built-in plugin sources, command sources.
    `relative_dir` is relative to /usr/share/omarchy, e.g. "shell/plugins/bar"."""
    chemin = _dans_le_paquet(relative_dir)
    if chemin is None or not chemin.is_dir():
        return {"path": relative_dir, "entries": [], "reason": "Not a directory of /usr/share/omarchy."}
    refus = _lecture_permise(chemin)
    if refus:
        return {"path": relative_dir, "entries": [], "reason": refus}
    entrees = []
    for enfant in sorted(chemin.iterdir())[:400]:
        entrees.append({"name": enfant.name + ("/" if enfant.is_dir() else ""),
                        "bytes": enfant.stat().st_size if enfant.is_file() else None})
    return {"path": str(chemin), "writable": False, "entries": entrees}


def omarchy_reference_read(relative_path: str) -> dict[str, Any]:
    """Read one file of the Omarchy package (/usr/share/omarchy, read-only),
    e.g. "default/hypr/bindings.lua" or "default/agents/skills/omarchy/plugins.md".
    Never edit these: copy what you need into the user config with the write tools."""
    chemin = _dans_le_paquet(relative_path)
    if chemin is None or not chemin.is_file():
        return {"path": relative_path, "content": None, "reason": "Not a file of /usr/share/omarchy."}
    refus = _lecture_permise(chemin)
    if refus:
        return {"path": relative_path, "content": None, "reason": refus}
    if chemin.stat().st_size > MAX_LECTURE:
        return {"path": str(chemin), "content": None, "reason": f"File exceeds {MAX_LECTURE} bytes."}
    try:
        contenu = chemin.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {"path": str(chemin), "content": None, "reason": "Binary file."}
    return {"path": str(chemin), "writable": False, "content": contenu}


# ── Les écritures, qui attendent l'opérateur ─────────────────────────────
#
# `async`, et l'attente dans un fil : FastMCP appelle un outil synchrone
# **dans la boucle d'événements** (`func_metadata.call_fn_with_arg_validation`,
# mesuré sur la version installée). Quatre minutes d'attente de l'opérateur
# y auraient gelé tout le backend — y compris le tour de chat qui doit
# afficher la carte d'accord.


async def omarchy_config_write(relative_path: str, content: str) -> dict[str, Any]:
    """Replace one user configuration file listed by omarchy_layout
    (e.g. ".config/hypr/bindings.lua", ".config/omarchy/shell.json") with
    `content` (the whole file). Waits up to 4 minutes for the operator's
    approval, then writes exactly this content, backs up the old file and
    verifies the result by SHA-256. Read the file first."""
    return _apres_attente(await asyncio.to_thread(
        _mcp.omarchy_config_write, relative_path, content, porte=_porte_qui_attend))


async def omarchy_plugin_file_write(relative_path: str, content: str) -> dict[str, Any]:
    """Replace one file of an existing user plugin, path "<plugin-id>/<file>"
    under ~/.config/omarchy/plugins. Waits for the operator's approval, then
    writes, backs up and verifies by SHA-256. Saved plugin files hot-reload.
    To change a built-in plugin, omarchy_plugin_clone it first."""
    return _apres_attente(await asyncio.to_thread(
        _mcp.omarchy_plugin_file_write, relative_path, content, porte=_porte_qui_attend))


async def omarchy_hook_write(relative_path: str, content: str) -> dict[str, Any]:
    """Replace or create one hook script, path "<event>.d/<script>" under
    ~/.config/omarchy/hooks (event dirs listed by omarchy_layout). Waits for
    the operator's approval, then writes and verifies by SHA-256."""
    return _apres_attente(await asyncio.to_thread(
        _mcp.omarchy_hook_write, relative_path, content, porte=_porte_qui_attend))


async def omarchy_plugin_clone(plugin_id: str) -> dict[str, Any]:
    """Copy a built-in Omarchy shell plugin (e.g. "omarchy.clock") into
    ~/.config/omarchy/plugins so it can be edited — the only supported way
    to customize a built-in plugin (`omarchy plugin clone`). Waits for the
    operator's approval; verified by the new plugin directory appearing."""
    if not _ID_PLUGIN.match(plugin_id or ""):
        return {"plugin_id": plugin_id, "executed": False, "verified": False, "verdict": "deny",
                "reason": "Invalid plugin id."}
    service = _mcp.get_runtime_service()
    if service is None:
        return {"plugin_id": plugin_id, "executed": False, "verified": False, "verdict": "deny",
                "reason": "Omarchy integration is not bound to the runtime container."}
    from .command_executor import OmarchyCommandExecutor

    executeur = service.command_executor
    attendant = OmarchyCommandExecutor(executeur._environment, _porte_qui_attend(executeur.aegis))
    avant = {p.get("name") for p in plugin_inventory().get("plugins", [])}

    def _vu_apres(_resultat: object) -> tuple[bool, str]:
        nouveaux = sorted({p.get("name") for p in plugin_inventory().get("plugins", [])} - avant)
        if nouveaux:
            return True, f"New user plugin: {', '.join(nouveaux)}"
        return False, "No new user plugin directory appeared after the command ran."

    resultat = await asyncio.to_thread(
        attendant.execute, ("plugin", "clone", plugin_id), timeout_seconds=60.0, verifier=_vu_apres)
    return _apres_attente({
        "plugin_id": plugin_id, "executed": resultat.executed, "verified": resultat.verified,
        "verdict": resultat.verdict, "exit_code": resultat.exit_code, "stdout": resultat.stdout,
        "stderr": resultat.stderr, "verification_detail": resultat.verification_detail,
        "reason": resultat.reason,
    })


#: Exposés à l'agent par MCP (`backend/mcp_server/__init__.py`). Les
#: lectures de plugin et de hook viennent telles quelles de `mcp.py`.
OUTILS_AGENT = (
    omarchy_layout, omarchy_reference_list, omarchy_reference_read,
    _mcp.omarchy_plugin_file_list, _mcp.omarchy_plugin_file_read, _mcp.omarchy_hook_list,
    _mcp.omarchy_hook_read, omarchy_config_write, omarchy_plugin_file_write, omarchy_hook_write,
    omarchy_plugin_clone,
)
