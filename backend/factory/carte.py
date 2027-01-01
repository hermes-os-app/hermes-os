"""La carte du projet : ce que contient le workspace, en signatures, générée par Hermes OS pour le constructeur.

Carnet (fact_964a5dc0666f, 2026-10-30), t6-2 : 20 min et 7 appels de modèle à relire en entier `static/index.html` (40 ko)
et `cli/cli.py` pour écrire deux fichiers de tests, sans rien écrire ; chaque lecture grossissait le contexte (~45 000
jetons, compactions de 100 à 145 s). Plandex donne au modèle une carte du dépôt (arbre syntaxique) plutôt que les fichiers.
Ici : chemins et tailles, et pour le code les signatures (classes, fonctions, routes), pour une page ses `id`. Rien n'est
exécuté : `ast.parse` lit le source.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

PLAFOND = 6000
_IGNORES = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
            ".ruff_cache", "dist", "build"}
_ID = re.compile(r"""\bid\s*=\s*["']([\w:-]+)["']""")
_FONCTION_JS = re.compile(r"(?:^|\s)(?:async\s+)?function\s+(\w+)\s*\(|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?\(")
_ROUTE = {"get", "post", "put", "patch", "delete"}


def _arguments(f: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    noms = [a.arg for a in f.args.args if a.arg not in ("self", "cls")]
    return ", ".join(noms[:6]) + (", …" if len(noms) > 6 else "")


def _route(f: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    for d in f.decorator_list:
        if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in _ROUTE and d.args \
                and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str):
            return f"{d.func.attr.upper()} {d.args[0].value} → "
    return ""


def _python(texte: str) -> list[str]:
    try:
        arbre = ast.parse(texte)
    except SyntaxError as exc:
        return [f"  (syntaxe invalide ligne {exc.lineno})"]
    lignes = []
    for n in arbre.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lignes.append(f"  {_route(n)}def {n.name}({_arguments(n)})")
        elif isinstance(n, ast.ClassDef):
            methodes = [m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            champs = [t.target.id for t in n.body if isinstance(t, ast.AnnAssign) and isinstance(t.target, ast.Name)]
            detail = (f" champs: {', '.join(champs[:10])}" if champs else "") + \
                     (f" méthodes: {', '.join(methodes[:10])}" if methodes else "")
            lignes.append(f"  class {n.name}{detail}")
    return lignes


def _fichier(p: Path, rel: str) -> list[str]:
    try:
        taille = p.stat().st_size
    except OSError:
        return []
    tete = f"- {rel} ({taille} o)"
    if taille > 400_000 or p.suffix not in (".py", ".js", ".mjs", ".ts", ".html", ".htm"):
        return [tete]
    try:
        texte = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [tete]
    if p.suffix == ".py":
        return [tete, *_python(texte)]
    if p.suffix in (".html", ".htm"):
        ids = sorted(set(_ID.findall(texte)))
        return [tete, f"  ids: {', '.join(ids[:40])}" + (" …" if len(ids) > 40 else "")] if ids else [tete]
    noms = [a or b for a, b in _FONCTION_JS.findall(texte)]
    return [tete, f"  fonctions: {', '.join(noms[:30])}"] if noms else [tete]


def carte(workspace: str, faites: list[str] | None = None) -> str:
    """La carte, bornée à `PLAFOND` caractères ; « » pour un workspace vide."""
    if not workspace or not Path(workspace).is_dir():
        return ""
    lignes: list[str] = []
    for dossier, sous, fichiers in os.walk(workspace):
        sous[:] = sorted(s for s in sous if s not in _IGNORES)
        for f in sorted(fichiers):
            p = Path(dossier) / f
            lignes += _fichier(p, p.relative_to(workspace).as_posix())
    if not lignes:
        return ""
    entete = ("Générée par Hermes OS à l'instant : fichiers, tailles, signatures. Ne relis pas un fichier en entier si la "
              "carte suffit ; pour un détail, une recherche ciblée (search_files) plutôt qu'une lecture complète.")
    if faites:
        entete += f"\nTâches du plan déjà validées : {', '.join(faites)}."
    texte = "\n".join(lignes)
    if len(texte) > PLAFOND:
        texte = texte[:PLAFOND].rsplit("\n", 1)[0] + "\n… (carte tronquée)"
    return f"{entete}\n{texte}"
