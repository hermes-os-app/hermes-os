"""La mémoire que Hermes Agent tient lui-même, vue depuis Hermes OS (Lot F, item 39).

Deux mémoires coexistent. Celle de Hermes OS (`memory_long`) et celle de
l'agent : `MEMORY.md` et `USER.md` sous `$HERMES_HOME/memories`, que son
outil `memory` réécrit, entrées séparées par `\\n§\\n`
(`tools/memory_tool_store.py`, `ENTRY_DELIMITER`). La politique mémoire de
l'opérateur (§10, §14) demande une réponse complète à « qu'est-ce que tu
sais sur moi ? » : sans cette lecture, la moitié de la réponse manquait.

Lecture seule. Le fichier appartient à l'agent, qui l'écrit sous verrou ;
Hermes OS n'y écrit pas.
"""
from __future__ import annotations

import os
from pathlib import Path

#: Le séparateur de l'agent, recopié plutôt qu'importé : `.venv` n'a pas
#: les dépendances de l'agent (CLAUDE.md, « deux environnements »).
SEPARATEUR = "\n§\n"
FICHIERS = {"memoire": "MEMORY.md", "utilisateur": "USER.md"}


def dossier() -> Path:
    base = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    return Path(base) / "memories"


def lire(racine: Path | None = None) -> dict:
    racine = racine or dossier()
    sortie: dict = {"dossier": str(racine), "cibles": {}}
    for cible, nom in FICHIERS.items():
        chemin = racine / nom
        if not chemin.is_file():
            sortie["cibles"][cible] = {"fichier": nom, "present": False, "entrees": []}
            continue
        texte = chemin.read_text(encoding="utf-8", errors="replace")
        entrees = [e.strip() for e in texte.split(SEPARATEUR) if e.strip()]
        sortie["cibles"][cible] = {
            "fichier": nom, "present": True, "caracteres": len(texte),
            "entrees": [{"index": i, "texte": e} for i, e in enumerate(entrees)],
        }
    return sortie
