"""Read the active Omarchy theme palette without mutating the desktop."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .environment import OmarchyEnvironment

_THEME_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_NAMED_KEYS = (
    "accent", "cursor", "foreground", "background",
    "selection_foreground", "selection_background", "red", "green",
    "yellow", "blue", "magenta", "cyan", "bright_red", "bright_green",
    "bright_yellow", "bright_blue", "bright_magenta", "bright_cyan",
    "muted", "dark_foreground", "light_foreground", "bright_foreground",
    "dark_background", "darker_background", "lighter_background",
)


@dataclass(frozen=True)
class OmarchyThemePalette:
    theme: str
    mode: str
    source: str | None
    colors: dict[str, str]
    available: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"theme": self.theme, "mode": self.mode, "source": self.source, "colors": dict(self.colors), "available": self.available, "reason": self.reason}


def _theme_candidates(environment: OmarchyEnvironment, theme: str) -> tuple[Path, ...]:
    if not _THEME_NAME.fullmatch(theme):
        return ()
    roots = [Path.home() / ".config" / "omarchy" / "themes"]
    if environment.omarchy_path is not None:
        roots.append(environment.omarchy_path / "themes")
    return tuple(root / theme / "colors.toml" for root in roots)


def _semanticize(raw: dict[str, Any]) -> dict[str, str]:
    colors: dict[str, str] = {}
    for key in _NAMED_KEYS:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            colors[key] = value.strip()
    for index in range(16):
        value = raw.get(f"color{index}")
        if isinstance(value, str) and value.strip():
            colors[f"color{index}"] = value.strip()

    aliases = {
        "red": "color1", "green": "color2", "yellow": "color3",
        "blue": "color4", "magenta": "color5", "cyan": "color6",
        "bright_red": "color9", "bright_green": "color10",
        "bright_yellow": "color11", "bright_blue": "color12",
        "bright_magenta": "color13", "bright_cyan": "color14",
    }
    for semantic, source in aliases.items():
        if semantic not in colors and source in colors:
            colors[semantic] = colors[source]
    if "selection" not in colors and "selection_background" in colors:
        colors["selection"] = colors["selection_background"]
    if "accent" not in colors and "blue" in colors:
        colors["accent"] = colors["blue"]
    return colors


def read_theme_palette(environment: OmarchyEnvironment, theme: str) -> OmarchyThemePalette:
    normalized = theme.strip()
    if not _THEME_NAME.fullmatch(normalized):
        return OmarchyThemePalette(normalized, "dark", None, {}, False, "Invalid theme name.")
    for candidate in _theme_candidates(environment, normalized):
        try:
            with candidate.open("rb") as handle:
                raw = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        mode = str(raw.get("mode") or "dark").lower()
        if mode not in {"dark", "light"}:
            mode = "dark"
        return OmarchyThemePalette(normalized, mode, str(candidate), _semanticize(raw), True, "Active Omarchy theme palette loaded.")
    return OmarchyThemePalette(normalized, "dark", None, {}, False, "Theme colors.toml could not be resolved.")


#: Où Omarchy pose le thème actif (`omarchy-theme-current` et
#: `omarchy-theme-color` lisent exactement ces fichiers).
def _dossier_etat() -> Path:
    return Path.home() / ".local" / "state" / "omarchy" / "current"


def empreinte_du_theme() -> str:
    """Change quand Omarchy change de thème : le flux temps réel la porte, le cockpit ne relit la palette que
    sur un changement."""
    try:
        return str((_dossier_etat() / "theme.name").stat().st_mtime_ns)
    except OSError:
        return ""


def read_active_palette(environment: OmarchyEnvironment, theme_from_cli: str = "") -> OmarchyThemePalette:
    """La palette du thème actif, sans exiger d'exécuter une commande.

    2026-09-27 : `/omarchy/theme/colors` demandait le nom du thème à
    `omarchy theme current`, qu'Aegis soumet — à raison — à validation
    humaine comme tout `system_command`. Le nom revenait vide, la palette
    « Invalid theme name. », et l'interface restait en SODIUM quel que
    soit le fond d'écran. Lire un fichier d'état n'exécute rien : c'est ce
    que fait `omarchy-theme-color` lui-même.
    """
    theme = theme_from_cli.strip()
    if theme:
        palette = read_theme_palette(environment, theme)
        if palette.available:
            return palette
    etat = _dossier_etat()
    try:
        nom = (etat / "theme.name").read_text(encoding="utf-8").strip()
    except OSError:
        nom = theme
    fichier = etat / "theme" / "colors.toml"
    if not _THEME_NAME.fullmatch(nom or "x"):
        return OmarchyThemePalette(nom, "dark", None, {}, False, "Invalid theme name.")
    try:
        with fichier.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return read_theme_palette(environment, nom) if nom else OmarchyThemePalette(
            "", "dark", None, {}, False, "No active Omarchy theme found.")
    mode = str(raw.get("mode") or "dark").lower()
    if mode not in {"dark", "light"}:
        mode = "dark"
    return OmarchyThemePalette(nom, mode, str(fichier), _semanticize(raw), True, "Active Omarchy theme palette loaded.")
