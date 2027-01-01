"""Un critère d'acceptation, une preuve : chaque critère est rattaché aux tests présents sur le disque, ou dit sans preuve.

Le rapport affirmait « qualité mesurée » pour tout le travail, sans dire quel critère était démontré par quoi. Ici, un
rattachement **lexical et déterministe** : les mots significatifs du critère (4 lettres ou plus, hors mots outils)
retrouvés dans le nom, la docstring ou le corps d'un test. C'est une hypothèse de rattachement, pas une preuve
sémantique : elle porte le libellé `lien_probable`, et un critère sans test reste `sans_preuve_trouvee` — jamais déclaré
satisfait. Les tests sont lus avec `ast`, rien n'est exécuté.
"""
from __future__ import annotations

import ast
import os
import re
import unicodedata
from pathlib import Path

_IGNORES = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
_OUTILS = {"avec", "dans", "pour", "chaque", "tout", "tous", "toute", "toutes", "sont", "est", "les", "des", "une",
           "que", "qui", "sur", "par", "pas", "entre", "puis", "comme", "ainsi", "doit", "doivent", "peut", "plus",
           "moins", "leur", "leurs", "elle", "elles", "from", "with", "that", "this", "each", "should", "must"}
SEUIL = 2
MAX_PAR_CRITERE = 3


def _mots(texte: str) -> set[str]:
    nu = unicodedata.normalize("NFD", texte.lower())
    nu = "".join(c for c in nu if unicodedata.category(c) != "Mn")
    return {m for m in re.findall(r"[a-z0-9]{4,}", nu) if m not in _OUTILS}


def tests_du_disque(workspace: str) -> list[tuple[str, set[str]]]:
    """`(fichier::test, mots)` pour chaque fonction `test_*` des fichiers pytest."""
    racine = Path(workspace)
    trouves: list[tuple[str, set[str]]] = []
    for dossier, sous, fichiers in os.walk(workspace):
        sous[:] = [s for s in sous if s not in _IGNORES]
        for f in fichiers:
            if not (f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py"))):
                continue
            chemin = Path(dossier) / f
            try:
                source = chemin.read_text(encoding="utf-8", errors="replace")
                arbre = ast.parse(source)
            except (OSError, SyntaxError):
                continue
            for n in ast.walk(arbre):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
                    corps = ast.get_source_segment(source, n) or n.name
                    trouves.append((f"{chemin.relative_to(racine).as_posix()}::{n.name}", _mots(n.name.replace("_", " ") + " " + corps)))
    return trouves


def rattacher(criteres: list[str], workspace: str, tests_verts: bool | None) -> list[dict]:
    """Un dict par critère : `etat` (`lien_probable` | `sans_preuve_trouvee`), `tests` rattachés, `tests_verts` global."""
    tests = tests_du_disque(workspace) if workspace and Path(workspace).is_dir() else []
    sortie = []
    for critere in criteres:
        mots = _mots(critere)
        scores = sorted(((len(mots & m), nom) for nom, m in tests), reverse=True)
        liens = [nom for s, nom in scores if s >= min(SEUIL, max(1, len(mots)))][:MAX_PAR_CRITERE]
        sortie.append({"critere": critere, "etat": "lien_probable" if liens else "sans_preuve_trouvee",
                       "tests": liens, "tests_verts": tests_verts if liens else None})
    return sortie
