"""Traduit `/workspace` en chemin de l'hôte pour les serveurs MCP qui y tournent.

Mesuré le 2026-10-21 (test de bout en bout, projet `test-docker-rea`) : le
terminal de l'agent est dans Docker et voit le workspace sur `/workspace`, mais
`rea` — comme tout serveur MCP en stdio — tourne **sur l'hôte**, où ce chemin
n'existe pas. `mcp__rea__open_binary` a répondu `ENOENT` sur
`/workspace/advanced-systemcare-setup.exe`, le modèle a conclu que rea était
inutilisable et a refait l'analyse avec `pefile` dans le conteneur : la
mission « utilise le MCP rea » s'est exécutée sans lui, sans une ligne d'erreur
côté mission.

Le modèle ne connaît que le chemin du conteneur ; on ne lui demande pas de
deviner celui de l'hôte. Ce crochet réécrit, dans les arguments d'un outil MCP,
tout chemin `/workspace[/…]` vers `HERMES_OS_WORKSPACE` (posé par
`hermes_agent_acp.py`, c'est le dossier réellement monté). Un chemin qui sort
du workspace après normalisation (`/workspace/../etc`) est refusé, pas traduit.

Sans dépendance hors bibliothèque standard : il tourne sous l'interpréteur de
l'agent (voir `acp_tool_guard.py`).
"""
from __future__ import annotations

import json
import ntpath
import os
import posixpath
import sys

RACINE_CONTENEUR = "/workspace"


class HorsWorkspace(ValueError):
    pass


def traduire(valeur: str, racine_hote: str) -> str:
    """`/workspace/x` → `<racine_hote>/x` ; toute autre chaîne est rendue telle quelle."""
    if valeur != RACINE_CONTENEUR and not valeur.startswith(RACINE_CONTENEUR + "/"):
        return valeur
    # Normaliser le chemin entier : `normpath("/../x")` borne à la racine et
    # ferait disparaître le `..` qui sort du workspace.
    normal = posixpath.normpath(valeur)
    if normal != RACINE_CONTENEUR and not normal.startswith(RACINE_CONTENEUR + "/"):
        raise HorsWorkspace(valeur)
    return racine_hote + normal[len(RACINE_CONTENEUR):]


def ancrer_relatif(valeur: str, racine_hote: str) -> str:
    """Un chemin relatif d'un outil `files_*` est relatif au workspace de la
    session, comme pour tous les outils de l'agent dans le conteneur.

    Mesuré le 2026-10-21 : `files_apply(path="RAPPORT_RE.md")` était résolu par
    le serveur MCP depuis *son* répertoire courant (le dépôt Hermes OS) et
    refusé « outside the project's root » — le rapport de la mission n'a pas
    pu être écrit, alors que le chemin était exact pour le modèle."""
    # « C:\\… » est déjà complet : collé derrière la racine du projet, il ne désignait plus rien (2026-12-28).
    if not valeur or valeur.startswith(("/", "~")) or ntpath.splitdrive(valeur)[0]:
        return valeur
    normal = posixpath.normpath(posixpath.join(racine_hote, valeur))
    if normal != racine_hote and not normal.startswith(racine_hote + "/"):
        raise HorsWorkspace(valeur)
    return normal


def _traduire_partout(objet, racine_hote: str):
    if isinstance(objet, str):
        return traduire(objet, racine_hote)
    if isinstance(objet, list):
        return [_traduire_partout(v, racine_hote) for v in objet]
    if isinstance(objet, dict):
        return {k: _traduire_partout(v, racine_hote) for k, v in objet.items()}
    return objet


def main() -> int:
    try:
        charge = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        sys.stderr.write("chemins_hote_mcp: malformed hook payload\n")
        return 2
    args = charge.get("tool_input") if isinstance(charge, dict) else None
    if not isinstance(args, dict):
        args = charge.get("args") if isinstance(charge, dict) else None
    if not isinstance(args, dict):
        return 0
    racine = os.environ.get("HERMES_OS_WORKSPACE", "").rstrip("/")
    if not racine or not os.path.isabs(racine):
        # Sans racine hôte connue on ne devine rien : l'outil échouera de lui-même.
        return 0
    try:
        nouveau = _traduire_partout(args, racine)
        # Les outils de fichiers du serveur hermes_ollama résolvent un chemin
        # relatif depuis leur propre répertoire courant : on l'ancre.
        if str(charge.get("tool_name") or "").startswith("mcp__hermes_ollama__files_") \
                and isinstance(nouveau.get("path"), str):
            nouveau = {**nouveau, "path": ancrer_relatif(nouveau["path"], racine)}
    except HorsWorkspace as exc:
        sys.stdout.write(json.dumps({
            "action": "block",
            "message": f"Chemin hors du workspace refusé : {exc}",
        }, ensure_ascii=False))
        return 0
    if nouveau != args:
        sys.stdout.write(json.dumps({"action": "modify", "args": nouveau}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
