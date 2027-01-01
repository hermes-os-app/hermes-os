"""Exécuter des tests sur un workspace, isolé.

Le code évalué — écrit par le modèle ou par l'agent — ne tourne jamais dans
le processus du backend ni sur l'hôte sans confinement : on reprend le
bac à sable de la batterie (`benchmark_suite/sandbox.py` : bwrap, réseau
coupé, écriture confinée, RLIMIT_AS), étendu à un dossier entier. Le
workspace est **copié** avant exécution : un test qui écrit ne modifie pas
la preuve qu'on conserve.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from backend.benchmark_suite.sandbox import (
    SandboxUnavailableError, _memory_limiter, _python_executable, _racines_en_lecture,
)
from backend.security.sous_processus import environnement_minimal, executer_groupe

_MARQUEUR = "###QUALIF_TESTS###"

#: Lanceur minimal : importe chaque `test_*.py` du dossier et appelle chaque
#: `test_*` sans argument. Pas de pytest dans le bac (l'interpréteur système
#: ne l'a pas forcément) — les tests des corpus s'en passent volontairement.
_LANCEUR = r'''
import importlib.util, json, sys, traceback, pathlib
sys.path.insert(0, ".")
resultats = []
for fichier in sorted(pathlib.Path(".").rglob("test_*.py")):
    if any(p.startswith(".") for p in fichier.parts):
        continue
    nom = "_qualif_" + "_".join(fichier.with_suffix("").parts)
    try:
        spec = importlib.util.spec_from_file_location(nom, fichier)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:
        resultats.append({"test": str(fichier), "ok": False,
                          "erreur": "import: " + type(exc).__name__ + ": " + str(exc)[:300]})
        continue
    for attr in sorted(dir(module)):
        if attr.startswith("test_") and callable(getattr(module, attr)):
            try:
                getattr(module, attr)()
                resultats.append({"test": f"{fichier}::{attr}", "ok": True})
            except Exception as exc:
                resultats.append({"test": f"{fichier}::{attr}", "ok": False,
                                  "erreur": type(exc).__name__ + ": " + str(exc)[:300]})
print("###QUALIF_TESTS###")
print(json.dumps(resultats))
'''


def _commande(dossier: Path) -> list[str]:
    if not shutil.which("bwrap"):
        raise SandboxUnavailableError(
            "bwrap absent : refus d'exécuter du code écrit par un modèle sans confinement")
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session"]
    for chemin in _racines_en_lecture():
        cmd += ["--ro-bind", chemin, chemin]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--bind", str(dossier), str(dossier), "--chdir", str(dossier),
            "--setenv", "HOME", str(dossier), "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            _python_executable(), "_qualif_lanceur.py"]
    return cmd


def executer_tests(workspace: Path, *, tests_supplementaires: Optional[dict[str, str]] = None,
                   delai_s: float = 60.0) -> dict[str, Any]:
    """Copie `workspace`, y ajoute `tests_supplementaires` (tests cachés,
    jamais vus de l'agent), exécute tous les `test_*.py`. Rend
    `{"tests": [...], "passes", "total", "delai_depasse", "stderr"}`."""
    with tempfile.TemporaryDirectory(prefix="qualif_tests_") as tmp:
        copie = Path(tmp) / "ws"
        shutil.copytree(workspace, copie, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", ".hermes", "*.pyc"))
        for nom, contenu in (tests_supplementaires or {}).items():
            cible = copie / nom
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_text(contenu, encoding="utf-8")
        (copie / "_qualif_lanceur.py").write_text(_LANCEUR, encoding="utf-8")
        try:
            fini = executer_groupe(_commande(copie), capture_output=True, text=True,
                                   timeout=delai_s, preexec_fn=_memory_limiter(1 << 30),
                                   env=environnement_minimal())
        except subprocess.TimeoutExpired:
            return {"tests": [], "passes": 0, "total": 0, "delai_depasse": True, "stderr": ""}
        sortie = fini.stdout or ""
        if _MARQUEUR not in sortie:
            return {"tests": [], "passes": 0, "total": 0, "delai_depasse": False,
                    "stderr": (fini.stderr or "")[-1000:]}
        try:
            tests = json.loads(sortie.split(_MARQUEUR, 1)[1].strip())
        except ValueError:
            return {"tests": [], "passes": 0, "total": 0, "delai_depasse": False,
                    "stderr": "sortie du lanceur illisible"}
        return {"tests": tests, "passes": sum(1 for t in tests if t.get("ok")),
                "total": len(tests), "delai_depasse": False,
                "stderr": (fini.stderr or "")[-1000:]}


def ecrire_fichiers(dossier: Path, fichiers: dict[str, str]) -> None:
    for nom, contenu in fichiers.items():
        chemin = (dossier / nom).resolve()
        if dossier.resolve() not in chemin.parents:
            raise ValueError(f"chemin hors du workspace refusé : {nom!r}")
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")


def commande_bwrap(cmd: list[str], *, ecriture: list[Path], lecture: list[Path],
                   cwd: Optional[Path] = None) -> list[str]:
    """`cmd` enveloppé dans bwrap : réseau coupé, système en lecture seule,
    écriture limitée à `ecriture`. Pour un pilote qui exécute du code de
    modèle (LiveCodeBench) avec l'interpréteur de son environnement — dont
    la cible réelle (Python géré par uv) est ajoutée en lecture."""
    if not shutil.which("bwrap"):
        raise SandboxUnavailableError(
            "bwrap absent : refus d'exécuter du code écrit par un modèle sans confinement")
    lus = {str(p) for p in _racines_en_lecture()}
    for p in lecture:
        p = Path(p)
        lus.add(str(p))
        if p.exists():
            lus.add(str(p.resolve()))
    # Un venv uv pointe vers `cpython-3.11-…/bin/python3.11`, lui-même un
    # lien vers `cpython-3.11.16-…` : chaque maillon doit exister dans le bac.
    maillon = Path(cmd[0])
    for _ in range(8):
        lus.add(str(maillon.parent.parent))
        if not maillon.is_symlink():
            break
        cible = Path(os.readlink(maillon))
        maillon = cible if cible.is_absolute() else (maillon.parent / cible)
    for parent in Path(cmd[0]).resolve().parents:
        if parent.is_symlink() or parent == Path(cmd[0]).resolve().parent.parent:
            lus.add(str(parent))
    for p in list(lus):
        for parent in Path(p).parents:
            if parent.is_symlink():
                lus.add(str(parent.resolve()))
    sortie = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session"]
    for chemin in sorted(lus):
        if Path(chemin).exists():
            sortie += ["--ro-bind", chemin, chemin]
    sortie += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for p in ecriture:
        sortie += ["--bind", str(p), str(p)]
    if cwd is not None:
        sortie += ["--chdir", str(cwd)]
    sortie += ["--setenv", "PYTHONDONTWRITEBYTECODE", "1", *cmd]
    return sortie
