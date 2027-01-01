"""Omarchy user configuration inventory and governed editing."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from backend.security.aegis_engine import ActionRequest, Verdict

CONFIG_PATHS: tuple[str, ...] = (
    ".config/hypr/hyprland.lua", ".config/hypr/bindings.lua",
    ".config/hypr/monitors.lua", ".config/hypr/input.lua",
    ".config/hypr/looknfeel.lua", ".config/hypr/autostart.lua",
    ".config/hypr/hyprsunset.conf", ".config/hypr/xdph.conf",
    ".config/omarchy/shell.json", ".config/omarchy/shell.toml", ".XCompose",
    # Ces quatre-là étaient déjà déclarés comme racines de config Omarchy
    # par `environment.omarchy_user_config_roots` sans jamais figurer ici
    # (2026-09-19) — le chat ne pouvait ni lire ni personnaliser un
    # terminal alors que le code disait déjà que c'était dans le périmètre.
    ".config/alacritty/alacritty.toml", ".config/foot/foot.ini",
    ".config/kitty/kitty.conf", ".config/ghostty/config",
)
PLUGINS_RELATIVE = ".config/omarchy/plugins"
HOOKS_RELATIVE = ".config/omarchy/hooks"
MAX_CONFIG_READ_BYTES = 2 * 1024 * 1024
BACKUP_SUFFIX = ".bak"


@dataclass(frozen=True)
class OmarchyConfigEntry:
    path: str
    exists: bool
    size_bytes: int | None
    modified_at: float | None
    sha256: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path, "exists": self.exists, "size_bytes": self.size_bytes,
            "modified_at": self.modified_at, "sha256": self.sha256,
        }


def _safe_hash(path: Path) -> tuple[int | None, float | None, str | None]:
    try:
        stat = path.stat()
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return stat.st_size, stat.st_mtime, digest.hexdigest()
    except (OSError, ValueError):
        return None, None, None


def _entry(path: Path, display: str) -> OmarchyConfigEntry:
    if not path.is_file():
        return OmarchyConfigEntry(display, False, None, None, None)
    size, modified, digest = _safe_hash(path)
    return OmarchyConfigEntry(display, True, size, modified, digest)


def config_inventory() -> dict[str, object]:
    home = Path.home().resolve()
    entries = [_entry(home / relative, relative) for relative in CONFIG_PATHS]
    return {
        "root": str(home / ".config"),
        "entries": [entry.to_dict() for entry in entries],
        "existing_count": sum(1 for entry in entries if entry.exists),
        "known_count": len(entries),
    }


def plugin_inventory() -> dict[str, object]:
    home = Path.home().resolve()
    root = home / PLUGINS_RELATIVE
    if not root.is_dir():
        return {"root": str(root), "plugins": [], "available": False}
    plugins: list[dict[str, object]] = []
    try:
        candidates = sorted(root.iterdir(), key=lambda item: item.name.casefold())
    except OSError:
        candidates = []
    for candidate in candidates:
        if candidate.name.startswith("."):
            continue
        kind = "directory" if candidate.is_dir() else "file" if candidate.is_file() else ""
        if not kind:
            continue
        try:
            modified_at = candidate.stat().st_mtime
        except OSError:
            modified_at = None
        plugins.append({
            "name": candidate.name, "path": str(candidate), "kind": kind, "modified_at": modified_at,
        })
    return {"root": str(root), "plugins": plugins, "available": True}


def _resolve_known_config(relative_path: str) -> tuple[str, Path] | None:
    candidate = relative_path.strip().replace("\\", "/")
    if candidate not in CONFIG_PATHS:
        return None
    root = Path.home().resolve()
    path = (root / candidate).resolve()
    try:
        path.relative_to(root / ".config")
    except ValueError:
        if candidate != ".XCompose" or path != root / ".XCompose":
            return None
    return candidate, path


def read_config(relative_path: str) -> dict[str, object]:
    """Read a known user config file, bounded to avoid becoming a file exfiltration API."""
    resolved = _resolve_known_config(relative_path)
    if resolved is None:
        return {"path": relative_path, "exists": False, "readable": False, "content": None, "reason": "Configuration path is not allowed."}
    display, path = resolved
    try:
        stat = path.stat()
        if stat.st_size > MAX_CONFIG_READ_BYTES:
            return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"Configuration exceeds the {MAX_CONFIG_READ_BYTES} byte read limit."}
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"path": display, "exists": False, "readable": True, "content": "", "reason": "Configuration file does not exist."}
    except (OSError, UnicodeError) as exc:
        return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"Configuration read failed: {exc}"}
    return {"path": display, "exists": True, "readable": True, "content": content, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "reason": ""}


def _backup_name_for(path: Path, backup: Path) -> bool:
    prefix = f"{path.name}."
    return (
        backup.parent == path.parent
        and backup.name.startswith(prefix)
        and backup.name.endswith(BACKUP_SUFFIX)
        and len(backup.name) > len(prefix) + len(BACKUP_SUFFIX)
    )


def backup_inventory(relative_path: str) -> dict[str, object]:
    """List only timestamped backups belonging to one known config file."""
    resolved = _resolve_known_config(relative_path)
    if resolved is None:
        return {"path": relative_path, "backups": [], "available": False, "reason": "Configuration path is not allowed."}
    display, path = resolved
    if not path.parent.is_dir():
        return {"path": display, "backups": [], "available": True, "reason": ""}

    entries: list[dict[str, object]] = []
    prefix = f"{path.name}."
    try:
        candidates = sorted(path.parent.glob(f"{prefix}*{BACKUP_SUFFIX}"), key=lambda item: item.stat().st_mtime, reverse=True)
    except OSError:
        candidates = []
    for backup in candidates:
        if not backup.is_file() or not _backup_name_for(path, backup):
            continue
        size, modified, digest = _safe_hash(backup)
        entries.append({
            "path": str(backup), "size_bytes": size, "modified_at": modified, "sha256": digest,
        })
    return {"path": display, "backups": entries, "available": True, "reason": ""}


def _montrer_le_diff(aegis: object, path: Path, content: str, display: str) -> None:
    """Le diff de l'écriture, pour la carte d'accord du chat — quand la
    porte qui attend l'opérateur sait le montrer (`AegisQuiAttend.diff`)."""
    if not hasattr(aegis, "diff"):
        return
    from backend.security.annonce_accord import diff_unifie

    try:
        avant = path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError):
        avant = ""
    aegis.diff = diff_unifie(avant, content, display)


def write_config(
    relative_path: str,
    content: str,
    aegis: object,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, object]:
    """Write a known user configuration file after Aegis authorization."""
    resolved = _resolve_known_config(relative_path)
    if resolved is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Configuration path is not an allowed user-controlled Omarchy file.", "backup_path": None, "observed_sha256": None}

    display, path = resolved
    action = ActionRequest(
        action_type="omarchy_write",
        description=f"Write Omarchy user configuration {display}",
        target_path=str(path),
        requesting_agent="omarchy",
        task_id=task_id,
        project_id=project_id,
        # Le contenu fait partie de l'action : un accord donné pour ce diff
        # ne sert jamais à une autre écriture du même fichier.
        discriminants=(("path", str(path)), ("operation", "replace"),
                       ("contenu_sha256", hashlib.sha256(content.encode("utf-8")).hexdigest())),
    )
    _montrer_le_diff(aegis, path, content, display)
    decision = aegis.evaluate(action)
    if decision.verdict is not Verdict.ALLOW:
        return {"path": display, "executed": False, "verified": False, "verdict": decision.verdict.value, "reason": decision.reason, "backup_path": None, "observed_sha256": None,
                "approval_id": getattr(decision, "approval_id", None)}

    if len(content.encode("utf-8")) > MAX_CONFIG_READ_BYTES:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": f"Configuration exceeds the {MAX_CONFIG_READ_BYTES} byte write limit.", "backup_path": None, "observed_sha256": None}

    path.parent.mkdir(parents=True, exist_ok=True)
    backup: str | None = None
    try:
        if path.exists():
            backup_path = path.with_name(f"{path.name}.{int(time.time_ns())}.bak")
            shutil.copy2(path, backup_path)
            backup = str(backup_path)
        temporary = path.with_name(f".{path.name}.hermes-tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, ValueError) as exc:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.ALLOW.value, "backup_path": backup, "observed_sha256": None, "reason": f"Configuration write failed: {exc}"}

    expected = hashlib.sha256(content.encode("utf-8")).hexdigest()
    _, _, observed = _safe_hash(path)
    verified = observed == expected
    return {
        "path": display, "executed": True, "verified": verified, "verdict": Verdict.ALLOW.value,
        "backup_path": backup, "expected_sha256": expected, "observed_sha256": observed,
        "reason": "Configuration written and verified by read-back." if verified else "Configuration was written but read-back verification failed.",
    }


def restore_config(
    relative_path: str,
    backup_path: str,
    aegis: object,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, object]:
    """Restore one exact backup under Aegis, atomically, with read-back verification."""
    resolved = _resolve_known_config(relative_path)
    if resolved is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Configuration path is not allowed.", "backup_path": backup_path, "observed_sha256": None}
    display, path = resolved
    candidate = Path(backup_path).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Backup path cannot be resolved.", "backup_path": backup_path, "observed_sha256": None}
    if not candidate.is_file() or not _backup_name_for(path, candidate):
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Backup path is not a backup of the selected configuration file.", "backup_path": backup_path, "observed_sha256": None}
    source_hash = _safe_hash(candidate)[2]
    if source_hash is None:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Backup cannot be hashed.", "backup_path": str(candidate), "observed_sha256": None}

    action = ActionRequest(
        action_type="omarchy_write",
        description=f"Restore Omarchy user configuration {display} from backup",
        target_path=str(path),
        requesting_agent="omarchy",
        task_id=task_id,
        project_id=project_id,
        discriminants=(("path", str(path)), ("operation", "restore"), ("backup_sha256", source_hash)),
    )
    decision = aegis.evaluate(action)
    if decision.verdict is not Verdict.ALLOW:
        return {"path": display, "executed": False, "verified": False, "verdict": decision.verdict.value, "reason": decision.reason, "backup_path": str(candidate), "observed_sha256": None,
                "approval_id": getattr(decision, "approval_id", None)}

    try:
        previous = path.with_name(f"{path.name}.{int(time.time_ns())}.bak") if path.exists() else None
        if previous is not None:
            shutil.copy2(path, previous)
        temporary = path.with_name(f".{path.name}.hermes-restore-tmp")
        shutil.copy2(candidate, temporary)
        os.replace(temporary, path)
    except (OSError, ValueError) as exc:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.ALLOW.value, "reason": f"Configuration restore failed: {exc}", "backup_path": str(candidate), "observed_sha256": None}

    observed = _safe_hash(path)[2]
    verified = observed == source_hash
    return {
        "path": display, "executed": True, "verified": verified, "verdict": Verdict.ALLOW.value,
        "backup_path": str(candidate), "observed_sha256": observed, "source_sha256": source_hash,
        "reason": "Configuration restored and verified by read-back." if verified else "Configuration was restored but read-back verification failed.",
    }


# ── Fichiers *à l'intérieur* d'un plugin (2026-09-19) ──────────────────
#
# CONFIG_PATHS est une liste fermée de neuf fichiers connus — un plugin est
# une arborescence ouverte (manifest.json, un ou plusieurs .qml/.js, des
# sous-dossiers). Le confiner à PLUGINS_RELATIVE plutôt qu'à une liste de
# chemins exacts est donc la même discipline que `workspace_chat_tools
# .resolve_in_project` : la frontière est un dossier racine, jamais une
# liste de fichiers qui devrait être tenue à jour à la main pour chaque
# plugin installé. L'écriture reste refusée sur un plugin qui n'existe pas
# encore — créer un nouveau dossier par ce chemin contournerait le passage
# obligé par `omarchy_plugin_install` (git, vérifié, journalisé).

def _resolve_plugin_path(relative_path: str) -> tuple[str, Path] | None:
    candidate = relative_path.strip().replace("\\", "/").lstrip("/")
    if not candidate or candidate in (".", ".."):
        return None
    home = Path.home().resolve()
    root = (home / PLUGINS_RELATIVE).resolve()
    try:
        path = (root / candidate).resolve()
    except (OSError, ValueError):
        return None
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return candidate, path


def _plugin_directory_exists(display: str) -> bool:
    home = Path.home().resolve()
    root = (home / PLUGINS_RELATIVE).resolve()
    plugin_id = Path(display).parts[0]
    return (root / plugin_id).is_dir()


def plugin_file_list(plugin_id: str) -> dict[str, object]:
    """List every file inside one installed plugin's directory — read-only,
    and the step before reading or writing a specific file: a plugin is a
    directory tree, not a single known path like CONFIG_PATHS."""
    resolved = _resolve_plugin_path(plugin_id)
    if resolved is None:
        return {"plugin_id": plugin_id, "files": [], "available": False, "reason": "Plugin path is not allowed."}
    _, root = resolved
    if not root.is_dir():
        return {"plugin_id": plugin_id, "files": [], "available": False, "reason": "No such plugin directory."}
    files: list[dict[str, object]] = []
    try:
        candidates = sorted(p for p in root.rglob("*") if p.is_file())
    except OSError:
        candidates = []
    for path in candidates:
        size, modified, digest = _safe_hash(path)
        files.append({
            "path": str(path.relative_to(root.parent)), "size_bytes": size,
            "modified_at": modified, "sha256": digest,
        })
    return {"plugin_id": plugin_id, "files": files, "available": True, "reason": ""}


def plugin_file_read(relative_path: str) -> dict[str, object]:
    """Read one file inside a plugin's directory. Read-only, bounded to
    PLUGINS_RELATIVE the same way read_config is bounded to CONFIG_PATHS."""
    resolved = _resolve_plugin_path(relative_path)
    if resolved is None:
        return {"path": relative_path, "exists": False, "readable": False, "content": None, "reason": "Plugin file path is not allowed."}
    display, path = resolved
    try:
        stat = path.stat()
        if stat.st_size > MAX_CONFIG_READ_BYTES:
            return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"File exceeds the {MAX_CONFIG_READ_BYTES} byte read limit."}
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"path": display, "exists": False, "readable": True, "content": "", "reason": "File does not exist."}
    except (OSError, UnicodeError) as exc:
        return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"File read failed: {exc}"}
    return {"path": display, "exists": True, "readable": True, "content": content, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "reason": ""}


def plugin_file_write(
    relative_path: str,
    content: str,
    aegis: object,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, object]:
    """Write one file inside a plugin's directory after Aegis authorization
    — same shape and guarantees as write_config (backup, atomic replace,
    SHA-256 read-back verification), scoped to PLUGINS_RELATIVE instead of
    the fixed CONFIG_PATHS allowlist. Refuses a plugin directory that does
    not exist yet (see module note above)."""
    resolved = _resolve_plugin_path(relative_path)
    if resolved is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Plugin file path is not allowed.", "backup_path": None, "observed_sha256": None}
    display, path = resolved
    if not _plugin_directory_exists(display):
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Unknown plugin — install it first with omarchy_plugin_install.", "backup_path": None, "observed_sha256": None}

    action = ActionRequest(
        action_type="omarchy_write",
        description=f"Write Omarchy plugin file {display}",
        target_path=str(path),
        requesting_agent="omarchy",
        task_id=task_id,
        project_id=project_id,
        # Le contenu fait partie de l'action : un accord donné pour ce diff
        # ne sert jamais à une autre écriture du même fichier.
        discriminants=(("path", str(path)), ("operation", "replace"),
                       ("contenu_sha256", hashlib.sha256(content.encode("utf-8")).hexdigest())),
    )
    _montrer_le_diff(aegis, path, content, display)
    decision = aegis.evaluate(action)
    if decision.verdict is not Verdict.ALLOW:
        return {"path": display, "executed": False, "verified": False, "verdict": decision.verdict.value, "reason": decision.reason, "backup_path": None, "observed_sha256": None,
                "approval_id": getattr(decision, "approval_id", None)}

    if len(content.encode("utf-8")) > MAX_CONFIG_READ_BYTES:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": f"File exceeds the {MAX_CONFIG_READ_BYTES} byte write limit.", "backup_path": None, "observed_sha256": None}

    path.parent.mkdir(parents=True, exist_ok=True)
    backup: str | None = None
    try:
        if path.exists():
            backup_path = path.with_name(f"{path.name}.{int(time.time_ns())}.bak")
            shutil.copy2(path, backup_path)
            backup = str(backup_path)
        temporary = path.with_name(f".{path.name}.hermes-tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, ValueError) as exc:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.ALLOW.value, "backup_path": backup, "observed_sha256": None, "reason": f"File write failed: {exc}"}

    expected = hashlib.sha256(content.encode("utf-8")).hexdigest()
    _, _, observed = _safe_hash(path)
    verified = observed == expected
    return {
        "path": display, "executed": True, "verified": verified, "verdict": Verdict.ALLOW.value,
        "backup_path": backup, "expected_sha256": expected, "observed_sha256": observed,
        "reason": "File written and verified by read-back." if verified else "File was written but read-back verification failed.",
    }


# ── Hooks Omarchy (2026-09-19) ──────────────────────────────────────────
#
# `~/.config/omarchy/hooks/<event>.d/<script>` — des scripts shell
# qu'Omarchy exécute lui-même sur des événements du bureau (post-boot,
# theme-set, battery-low, ...). Même discipline que les fichiers de
# plugin : une racine, pas une liste fermée, parce que chaque catégorie
# d'événement peut porter un nombre arbitraire de scripts. La différence
# avec un plugin : le répertoire d'événement (`post-boot.d`, pas un
# identifiant de plugin) doit déjà exister — Omarchy définit les
# catégories d'événements qu'il reconnaît, ce module n'en invente aucune.

def _resolve_hook_path(relative_path: str) -> tuple[str, Path] | None:
    candidate = relative_path.strip().replace("\\", "/").lstrip("/")
    if not candidate or candidate in (".", ".."):
        return None
    home = Path.home().resolve()
    root = (home / HOOKS_RELATIVE).resolve()
    try:
        path = (root / candidate).resolve()
    except (OSError, ValueError):
        return None
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return candidate, path


def _hook_event_directory_exists(display: str) -> bool:
    home = Path.home().resolve()
    root = (home / HOOKS_RELATIVE).resolve()
    parts = Path(display).parts
    if len(parts) < 2:
        return False
    return (root / parts[0]).is_dir()


def hook_file_list(event_dir: str = "") -> dict[str, object]:
    """List hook scripts. `event_dir` empty lists every event category and
    every script inside all of them; given, lists only that one category
    (e.g. \"post-boot.d\"). Read-only."""
    home = Path.home().resolve()
    root = (home / HOOKS_RELATIVE).resolve()
    base = root
    if event_dir.strip():
        resolved = _resolve_hook_path(event_dir)
        if resolved is None:
            return {"event_dir": event_dir, "files": [], "available": False, "reason": "Hook path is not allowed."}
        _, base = resolved
    if not base.is_dir():
        return {"event_dir": event_dir, "files": [], "available": False, "reason": "No such hooks directory."}
    files: list[dict[str, object]] = []
    try:
        candidates = sorted(p for p in base.rglob("*") if p.is_file())
    except OSError:
        candidates = []
    for path in candidates:
        size, modified, digest = _safe_hash(path)
        files.append({
            "path": str(path.relative_to(root)), "size_bytes": size,
            "modified_at": modified, "sha256": digest,
        })
    return {"event_dir": event_dir, "files": files, "available": True, "reason": ""}


def hook_file_read(relative_path: str) -> dict[str, object]:
    """Read one hook script's full contents. Read-only, bounded to
    HOOKS_RELATIVE."""
    resolved = _resolve_hook_path(relative_path)
    if resolved is None:
        return {"path": relative_path, "exists": False, "readable": False, "content": None, "reason": "Hook path is not allowed."}
    display, path = resolved
    try:
        stat = path.stat()
        if stat.st_size > MAX_CONFIG_READ_BYTES:
            return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"File exceeds the {MAX_CONFIG_READ_BYTES} byte read limit."}
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"path": display, "exists": False, "readable": True, "content": "", "reason": "File does not exist."}
    except (OSError, UnicodeError) as exc:
        return {"path": display, "exists": True, "readable": False, "content": None, "reason": f"File read failed: {exc}"}
    return {"path": display, "exists": True, "readable": True, "content": content, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "reason": ""}


def hook_file_write(
    relative_path: str,
    content: str,
    aegis: object,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, object]:
    """Write one hook script after Aegis authorization — same shape and
    guarantees as write_config/plugin_file_write. Refuses an event
    category directory that does not exist (see module note above): this
    can add or edit a script inside an existing category, never invent a
    new one Omarchy would not recognize."""
    resolved = _resolve_hook_path(relative_path)
    if resolved is None:
        return {"path": relative_path, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Hook path is not allowed.", "backup_path": None, "observed_sha256": None}
    display, path = resolved
    if not _hook_event_directory_exists(display):
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": "Unknown hook event category — this module does not create new ones.", "backup_path": None, "observed_sha256": None}

    action = ActionRequest(
        action_type="omarchy_write",
        description=f"Write Omarchy hook script {display}",
        target_path=str(path),
        requesting_agent="omarchy",
        task_id=task_id,
        project_id=project_id,
        # Le contenu fait partie de l'action : un accord donné pour ce diff
        # ne sert jamais à une autre écriture du même fichier.
        discriminants=(("path", str(path)), ("operation", "replace"),
                       ("contenu_sha256", hashlib.sha256(content.encode("utf-8")).hexdigest())),
    )
    _montrer_le_diff(aegis, path, content, display)
    decision = aegis.evaluate(action)
    if decision.verdict is not Verdict.ALLOW:
        return {"path": display, "executed": False, "verified": False, "verdict": decision.verdict.value, "reason": decision.reason, "backup_path": None, "observed_sha256": None,
                "approval_id": getattr(decision, "approval_id", None)}

    if len(content.encode("utf-8")) > MAX_CONFIG_READ_BYTES:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.DENY.value, "reason": f"File exceeds the {MAX_CONFIG_READ_BYTES} byte write limit.", "backup_path": None, "observed_sha256": None}

    path.parent.mkdir(parents=True, exist_ok=True)
    backup: str | None = None
    try:
        if path.exists():
            backup_path = path.with_name(f"{path.name}.{int(time.time_ns())}.bak")
            shutil.copy2(path, backup_path)
            backup = str(backup_path)
        temporary = path.with_name(f".{path.name}.hermes-tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, ValueError) as exc:
        return {"path": display, "executed": False, "verified": False, "verdict": Verdict.ALLOW.value, "backup_path": backup, "observed_sha256": None, "reason": f"File write failed: {exc}"}

    expected = hashlib.sha256(content.encode("utf-8")).hexdigest()
    _, _, observed = _safe_hash(path)
    verified = observed == expected
    return {
        "path": display, "executed": True, "verified": verified, "verdict": Verdict.ALLOW.value,
        "backup_path": backup, "expected_sha256": expected, "observed_sha256": observed,
        "reason": "File written and verified by read-back." if verified else "File was written but read-back verification failed.",
    }
