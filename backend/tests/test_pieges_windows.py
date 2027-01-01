"""Les erreurs qui ne se voient que sous Windows, refusées ici (2026-12-29).

Quarante et une corrections sont venues d'un seul PC Windows, dont beaucoup de la même famille : un texte relu dans l'encodage de la
machine au lieu de l'UTF-8, un module ou un appel que Windows n'a pas. Le code marchait ici, sous Linux, et tombait ailleurs. Aucun
Windows ne tourne ici : ce test lit donc le code et refuse la forme fautive, où qu'elle réapparaisse.
"""
from __future__ import annotations

import ast
import warnings
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
DOSSIERS = ("backend", "installer", "packaging", "config", "scripts")

#: Absents de Python sous Windows : importés en tête, ils empêchent tout le fichier de se charger.
MODULES = {"fcntl", "pwd", "grp", "resource", "termios", "pty", "tty", "syslog"}
APPELS = {"os": {"getuid", "geteuid", "getgid", "getegid", "killpg", "setsid", "getpgid", "getpgrp", "getloadavg", "sched_getaffinity",
                 "sched_setaffinity", "nice", "mkfifo", "fork", "statvfs", "uname", "chown"},
          "signal": {"SIGKILL", "SIGHUP", "SIGUSR1", "SIGUSR2", "SIGSTOP", "SIGCONT", "SIGALRM"}}
#: Une fonction qui prononce un de ces mots a pensé à Windows.
GARDES = ("win32", "nt", "windows", "posix", "attributeerror", "hasattr")
#: Fichiers qui ne tournent jamais sous Windows, avec la raison.
LINUX_SEULEMENT = {
    "backend/maj/strata.py": "compile Strata depuis ses sources, chez l'auteur ; sous Windows, `installer/moteurs_windows.py`",
    "backend/benchmark_suite/reconnues/terminal_bench.py": "banc de l'auteur, dans Docker sous Linux",
}


def _mots(noeud: ast.AST) -> str:
    noms = [getattr(n, "id", "") or getattr(n, "attr", "") or (n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else "")
            for n in ast.walk(noeud)]
    return " " + " ".join(noms).lower().replace("_", " ") + " "


def _encodage(n: ast.Call) -> str:
    attribut = isinstance(n.func, ast.Attribute)
    nom = n.func.attr if attribut else getattr(n.func, "id", "")
    cles = {k.arg for k in n.keywords}
    if None in cles or "encoding" in cles:
        return ""
    if attribut and ((nom == "read_text" and not n.args) or (nom == "write_text" and len(n.args) < 2)):
        return f"{nom} sans encodage"
    if nom == "open" and not attribut:
        mode = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
        if mode is None or (isinstance(mode, ast.Constant) and "b" not in str(mode.value)):
            return "open sans encodage"
    if attribut and nom in ("run", "Popen", "check_output", "check_call") and {"text", "universal_newlines"} & cles:
        return f"{nom} en texte sans encodage"
    return ""


def pieges(source: str) -> list[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        arbre = ast.parse(source)
    vus = []
    for n in arbre.body:
        noms = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
        vus += [f"{n.lineno}: import {m} en tête, absent sous Windows" for m in noms if m in MODULES]

    def lire(noeud: ast.AST, garde: bool) -> None:
        for n in ast.iter_child_nodes(noeud):
            g = garde
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                g = garde or any(f" {m} " in _mots(n) for m in GARDES)
            if isinstance(n, ast.Call):
                if quoi := _encodage(n):
                    vus.append(f"{n.lineno}: {quoi}")
                if getattr(n.func, "attr", "") == "strftime" and any(isinstance(a, ast.Constant) and "%-" in str(a.value) for a in n.args):
                    vus.append(f"{n.lineno}: strftime « %- », refusé par Windows")
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.attr in APPELS.get(n.value.id, ()) and not g:
                vus.append(f"{n.lineno}: {n.value.id}.{n.attr} sans penser à Windows, qui ne l'a pas")
            lire(n, g)

    lire(arbre, False)
    return vus


def test_aucun_piege_windows_dans_le_code_livre():
    trouves = []
    for f in sorted(x for d in DOSSIERS for x in (RACINE / d).rglob("*.py")):
        nom = f.relative_to(RACINE).as_posix()
        if "/tests/" in nom or "node_modules" in nom:
            continue
        trouves += [f"{nom}:{p}" for p in pieges(f.read_text(encoding="utf-8")) if nom not in LINUX_SEULEMENT or "encodage" in p]
    assert not trouves, "sous Windows, ceci tombe ou lit mal les accents :\n" + "\n".join(trouves)


@pytest.mark.parametrize("fautif", [
    "import fcntl", "from resource import getrlimit", "p.read_text()", "p.write_text(x)", "open(p)", "open(p, 'w')",
    "subprocess.run(a, text=True)", "def f():\n    os.killpg(1, 9)", "os.kill(1, signal.SIGKILL)", "d.strftime('%-d/%m')"])
def test_chaque_piege_est_reconnu(fautif):
    assert len(pieges(fautif)) == 1


@pytest.mark.parametrize("juste", [
    "def f():\n    import fcntl", "p.read_text(encoding='utf-8')", "p.read_text('utf-8')", "open(p, 'rb')", "open(p, encoding='utf-8')",
    "subprocess.run(a, capture_output=True)", "subprocess.run(a, text=True, encoding='utf-8')", "subprocess.run(a, **k)",
    "def f():\n    if os.name == 'nt':\n        return\n    os.killpg(1, 9)", "d.strftime('%d/%m')"])
def test_le_code_juste_n_est_pas_accuse(juste):
    assert not pieges(juste)
