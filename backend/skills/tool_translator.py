"""Les noms d'outils d'une Skill importée, traduits vers ceux de Hermes Agent
(§9.3 Lot D, item 24).

## Pourquoi une table, et pourquoi elle est courte

Une Skill publiée sur GitHub ou agentskills.io est presque toujours écrite
pour Claude Code : son `allowed-tools` dit `Bash Read Edit`, son corps
« utilise `Grep` ». Hermes Agent n'a aucun de ces noms — ses outils
s'appellent `terminal`, `read_file`, `patch`, `search_files`
(`toolsets.py::_HERMES_CORE_TOOLS`, relu le 2026-10-01). Un modèle qui lit
« appelle `Bash` » cherche un outil qui n'existe pas.

La table ne couvre que des équivalences **vérifiées** contre la liste des
outils de l'agent. Un nom absent n'est jamais deviné : il est rendu dans
`inconnus`, tel quel. Traduire `NotebookEdit` en `write_file` parce que
« ça écrit un fichier » serait inventer une capacité — l'agent croirait
éditer un notebook et corromprait son JSON.

## Ce qui n'est pas traduit, à dessein

Le corps en prose. OpenJarvis (`tool_translator.py`, commit 52659ca)
remplace chaque mot `Read` du corps : « Read the docs » devient
« read_file the docs ». Ici, seul un nom **entre accents graves** —
`` `Bash` `` ou `` `Bash(git:*)` `` — est considéré comme une référence
d'outil. Le reste de la prose appartient à l'auteur.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Union

#: Claude Code (et les agents qui reprennent ses noms, OpenClaw compris)
#: vers Hermes Agent. Chaque cible est dans `_HERMES_CORE_TOOLS`.
TRADUCTIONS: dict[str, str] = {
    "Bash": "terminal",
    "Read": "read_file",
    "Write": "write_file",
    "Edit": "patch",
    "MultiEdit": "patch",
    "Glob": "search_files",
    "Grep": "search_files",
    "LS": "search_files",
    "WebFetch": "web_extract",
    "WebSearch": "web_search",
    "Task": "delegate_task",
    "Agent": "delegate_task",
    "TodoWrite": "todo_list",
    # Noms d'OpenJarvis, que ses Skills exportées portent.
    "shell_exec": "terminal",
    "file_read": "read_file",
    "file_write": "write_file",
}

#: Les noms que l'agent porte déjà : une Skill écrite pour lui les cite
#: tels quels, et les « traduire » ne changerait rien.
OUTILS_HERMES: frozenset[str] = frozenset({
    "web_search", "web_extract", "terminal", "process_manage",
    "read_file", "write_file", "patch", "search_files",
    "vision_analyze", "image_generate",
    "skills_list", "skill_view", "skill_manage",
    # Depuis Hermes Agent 0.22.7, le navigateur est `browser_exec` (Python sur CDP) : `browser_navigate` et les
    # neuf autres ont disparu de l'agent. Une Skill qui les cite n'a plus d'outil en face.
    "browser_exec", "browser_cdp", "browser_dialog",
    "text_to_speech", "todo_list", "memory", "session_search", "clarify",
    "execute_code", "delegate_task",
})


@dataclass
class Traduction:
    """Ce qui a été traduit, et ce qui ne l'a pas été — les deux, toujours."""

    outils: list[str] = field(default_factory=list)
    traduits: dict[str, str] = field(default_factory=dict)
    inconnus: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"outils": self.outils, "traduits": self.traduits,
                "inconnus": self.inconnus}


def _tete(jeton: str) -> tuple[str, str]:
    """`Bash(git:*)` → (`Bash`, `(git:*)`) : seule la tête est un nom."""
    tete, parenthese, reste = jeton.partition("(")
    return tete.strip(), (parenthese + reste) if parenthese else ""


def _jetons(allowed: Union[str, Iterable, None]) -> list[str]:
    """`allowed-tools` est une chaîne (espaces ou virgules) ou une liste
    YAML, selon l'auteur. Les deux formes se lisent pareil."""
    if allowed is None:
        return []
    if isinstance(allowed, str):
        # Une virgule à l'intérieur de parenthèses (`Bash(a,b)`) n'est pas
        # un séparateur.
        morceaux, profondeur, courant = [], 0, ""
        for car in allowed:
            if car == "(":
                profondeur += 1
            elif car == ")":
                profondeur = max(0, profondeur - 1)
            if profondeur == 0 and (car.isspace() or car == ","):
                if courant:
                    morceaux.append(courant)
                courant = ""
                continue
            courant += car
        if courant:
            morceaux.append(courant)
        return morceaux
    return [str(x).strip() for x in allowed if str(x).strip()]


def traduire_outils(allowed: Union[str, Iterable, None]) -> Traduction:
    """Traduire `allowed-tools`. Un nom ni dans la table ni chez l'agent
    est gardé tel quel **et** nommé dans `inconnus` — jamais remplacé."""
    t = Traduction()
    for jeton in _jetons(allowed):
        tete, suffixe = _tete(jeton)
        if tete in TRADUCTIONS:
            cible = TRADUCTIONS[tete]
            t.traduits[tete] = cible
            t.outils.append(cible + suffixe)
        elif tete in OUTILS_HERMES:
            t.outils.append(jeton)
        else:
            t.outils.append(jeton)
            if tete not in t.inconnus:
                t.inconnus.append(tete)
    return t


#: Une référence d'outil dans la prose : un nom seul entre accents graves,
#: éventuellement suivi de ses arguments entre parenthèses.
_REFERENCE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)(\([^`]*\))?`")


def traduire_corps(corps: str) -> tuple[str, dict[str, str]]:
    """Traduire les références d'outils **entre accents graves** du corps.

    Rend le corps réécrit et les traductions appliquées. Un nom inconnu
    entre accents graves n'est pas signalé : c'est aussi la forme d'un
    identifiant de code, et le signaler noierait les vrais inconnus
    d'`allowed-tools` sous des faux positifs.
    """
    appliquees: dict[str, str] = {}

    def remplacer(m: re.Match) -> str:
        nom, args = m.group(1), m.group(2) or ""
        cible = TRADUCTIONS.get(nom)
        if cible is None:
            return m.group(0)
        appliquees[nom] = cible
        return f"`{cible}{args}`"

    return _REFERENCE.sub(remplacer, corps), appliquees


__all__ = ["OUTILS_HERMES", "TRADUCTIONS", "Traduction", "traduire_corps",
           "traduire_outils"]
