"""Ce qui doit être vert avant qu'une version parte chez les autres (2026-12-29).

La première mise à jour reçue par un autre PC y a cassé un onglet du Studio. Le bouton « Publier » ne vérifiait que deux choses : que tout
soit enregistré, et qu'il y ait du nouveau. Les tests existaient ; rien n'obligeait à les passer, et GitHub ne les lance plus. Ils tournent
donc ici, sur la copie exacte du commit qui part : la suite du serveur, celle de l'interface, puis chaque écran ouvert comme sur un PC
neuf (`scripts/validation/ecrans_pc_neuf.py`). Un seul rouge, et rien n'est publié.

Ce que ces contrôles ne voient pas : Windows lui-même. `test_pieges_windows.py` en refuse les erreurs connues, il ne le remplace pas.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

PARTS = 6
#: La suite entière dure 3 à 5 minutes en parts ; au-delà, un test s'est figé.
DELAI = 1800
_ROUGE = re.compile(r"^(?:FAILED|ERROR) .*|^.*(?: × | FAIL |error TS\d+|✖ \d+ problem).*", re.MULTILINE)


class ControleRouge(RuntimeError):
    """Un contrôle a échoué : la version n'est pas publiée."""


def _environnement() -> dict[str, str]:
    # Les réglages du service ne sont pas ceux d'un test : sans cela, une donnée réelle de ce PC pourrait faire passer ou échouer la suite.
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERMES_")}
    return env | {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def _lancer(nom: str, argv: list[str], dossier: Path) -> str:
    """Vide si c'est vert, sinon le nom du contrôle et ses premiers rouges."""
    try:
        r = subprocess.run(argv, cwd=dossier, env=_environnement(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=DELAI)
    except subprocess.TimeoutExpired:
        return f"{nom} : toujours pas fini après {DELAI // 60} min"
    if r.returncode == 0:
        return ""
    sortie = f"{r.stdout}\n{r.stderr}".strip()
    rouges = [" ".join(x.split()) for x in _ROUGE.findall(sortie)] or sortie.splitlines()[-3:]
    return f"{nom} : " + " ; ".join(x[:200] for x in rouges[:4])


def serveur(commit: Path) -> list[tuple[str, list[str], Path]]:
    """`pytest` en parts : d'un seul tenant, la suite dure treize minutes."""
    python = [str(commit / ".venv" / "bin" / "python"), "-m", "pytest", "-q", "-W", "ignore", "-p", "no:cacheprovider"]
    fichiers = sorted(str(f.relative_to(commit)) for f in (commit / "backend" / "tests").rglob("test_*.py"))
    if not fichiers:
        raise ControleRouge("aucun test trouvé dans le commit à publier")
    parts = [fichiers[i::PARTS] for i in range(PARTS)]
    return [(f"tests du serveur, part {i + 1}", [*python, *p], commit) for i, p in enumerate(parts) if p] \
        + [("tests du serveur, agent et outils", [*python, "tests"], commit)]


def interface(commit: Path) -> list[tuple[str, list[str], Path]]:
    f = commit / "frontend"
    outil = f / "node_modules" / ".bin"
    return [("types de l'interface", [str(outil / "tsc"), "--noEmit"], f),
            ("types du téléphone", [str(outil / "tsc"), "-p", "../mobile/jsconfig.json"], f),
            ("règles de l'interface", [str(outil / "eslint"), "src", "--quiet"], f),
            ("tests de l'interface", [str(outil / "vitest"), "run", "--maxWorkers=3", "--minWorkers=1"], f)]


def tests(commit: Path, version: Path, noter: Callable[[str], None]) -> None:
    """La suite du commit, avec les dépendances que la version vient d'installer."""
    # Des liens, pas une copie : ces dépendances pèsent plusieurs centaines de Mo.
    subprocess.run(["cp", "-al", str(version / "frontend" / "node_modules"), str(commit / "frontend" / "node_modules")], check=True, timeout=300)
    debut = time.monotonic()
    noter("Tests du serveur et de l'interface, environ 5 minutes")
    with ThreadPoolExecutor(max_workers=PARTS + 2) as fils:
        rouges = [x for x in fils.map(lambda c: _lancer(*c), [*serveur(commit), *interface(commit)]) if x]
    if rouges:
        raise ControleRouge("un contrôle est rouge, rien n'est publié : " + " | ".join(rouges))
    noter(f"Tests verts en {round((time.monotonic() - debut) / 60)} min")


def ecrans(commit: Path, version: Path, noter: Callable[[str], None]) -> None:
    noter("Chaque écran ouvert comme sur un PC neuf, environ 1 minute")
    r = subprocess.run([str(commit / ".venv" / "bin" / "python"), str(commit / "scripts" / "validation" / "ecrans_pc_neuf.py"), str(version)],
                       cwd=version, env=_environnement(), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600)
    if r.returncode:
        lignes = r.stdout.strip().splitlines()
        debut = next((i for i, x in enumerate(lignes) if " défaut(s)" in x), None)
        detail = lignes[debut + 1:] if debut is not None else (r.stderr or r.stdout).strip().splitlines()[-2:]
        raise ControleRouge("un écran ne s'affiche pas sur un PC neuf, rien n'est publié : " + " ; ".join(detail[:4]))


def coupures(commit: Path, precedente: Optional[Path], noter: Callable[[str], None]) -> None:
    """Trois arrêts brutaux en plein travail, puis l'aller-retour avec la version d'avant : ce que vit une mise à jour annulée."""
    noter("Coupures brutales et retour à la version précédente, environ 1 minute")
    r = subprocess.run([str(commit / ".venv" / "bin" / "python"), str(commit / "scripts" / "validation" / "coupure.py"), "3",
                        str(precedente or "")], cwd=commit, env=_environnement(), stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=900)
    if r.returncode:
        lignes = (r.stdout.strip() or r.stderr.strip()).splitlines()
        detail = [x for x in lignes if "repart en" not in x and not x.startswith(("graine", "arrêt demandé"))]
        raise ControleRouge("une coupure fait perdre ou doubler des données, rien n'est publié : " + " ; ".join(detail[:4] or lignes[-2:]))


def controler(commit: Path, version: Path, noter: Callable[[str], None], *, deja_verts: bool = False,
              precedente: Optional[Path] = None) -> None:
    """`deja_verts` : la suite a passé pour ce même commit. Les écrans, eux, se rejouent sur chaque construction."""
    from backend.maj.composants import INSTALLATION

    if not (commit / ".venv").exists():
        (commit / ".venv").symlink_to(INSTALLATION / ".venv")
    if deja_verts:
        noter("Tests déjà verts pour ce commit")
    else:
        tests(commit, version, noter)
    coupures(commit, precedente, noter)
    ecrans(commit, version, noter)

