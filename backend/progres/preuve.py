"""Un correctif de nuit n'est montré que s'il est prouvé : son test échoue sur le code d'avant, et passe sur le code d'après.

Ces tests sont écrits par un modèle et tournent sans que personne ne les ait lus. Ils passent donc dans un bac à sable : le système en
lecture seule, aucun réseau, et ni l'état de Hermes OS, ni les clés, ni le dossier de l'agent. Sans bac à sable, pas de preuve."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

DELAI_S = 300
_TEST = re.compile(r"(^|/)test_[^/]*\.py$")
#: Remplacés par un dossier vide. Le dépôt et ses dépendances restent lisibles, sinon aucun test ne se charge.
CACHES = (".hermes", ".config", ".local/share/hermes-os", ".ssh", ".gnupg", ".aws", ".mozilla", ".claude", "Documents", ".netrc", ".git-credentials")


def _commande(dossier: Path, tests: list[str]) -> list[str]:
    maison = Path.home()
    masques: list[str] = []
    for nom in CACHES:
        p = maison / nom
        if p.is_dir():
            masques += ["--tmpfs", str(p)]
        elif p.is_file():
            masques += ["--ro-bind", "/dev/null", str(p)]
    return ["bwrap", "--die-with-parent", "--unshare-all", "--new-session", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--tmpfs", "/run", *masques, "--bind", str(dossier), str(dossier), "--chdir", str(dossier), "--clearenv",
            "--setenv", "HOME", str(maison), "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HERMES_DATA_DIR", "/tmp/etat", "--setenv", "LANG", "C.UTF-8",
            str(dossier / ".venv/bin/python"), "-m", "pytest", "-q", "-x", "-W", "ignore", "-p", "no:cacheprovider", *tests]


def _lancer(dossier: Path, tests: list[str]) -> int:
    try:
        return subprocess.run(_commande(dossier, tests), capture_output=True, timeout=DELAI_S).returncode
    except subprocess.TimeoutExpired:
        return -1


def juger(fichiers: list[dict[str, Any]], copie: Path, base: str, relier: Callable[[Path], None],
          lancer: Callable[[Path, list[str]], int] = _lancer) -> str:
    """Vide si le correctif est prouvé ; sinon, pourquoi il ne l'est pas."""
    tests = [f["chemin"] for f in fichiers if f["etat"] == "ajouté" and _TEST.search(f["chemin"])]
    if not tests:
        return "aucun test ne reproduit la panne"
    if all(_TEST.search(f["chemin"]) for f in fichiers):
        return "un test, mais aucune correction"
    if lancer is _lancer and shutil.which("bwrap") is None:
        return "pas de bac à sable sur cette machine (bwrap) : les tests n'ont pas été lancés"
    if (code := lancer(copie, tests)) != 0:
        return "le test ne passe pas avec la correction" if code == 1 else "le test ne se lance pas"
    avant = Path(tempfile.mkdtemp(prefix="hermes-avant-", dir=copie.parent))
    try:
        subprocess.run(["git", "-C", str(copie), "worktree", "add", "--detach", "--quiet", str(avant / "code"), base], check=True, capture_output=True, timeout=300)
        code_avant = avant / "code"
        relier(code_avant)
        for t in tests:
            (code_avant / t).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(copie / t, code_avant / t)
        # 1 seul veut dire « des tests ont échoué » : une collecte cassée (2) ne montre pas la panne.
        if lancer(code_avant, tests) != 1:
            return "le test passe déjà sans la correction : il ne reproduit pas la panne"
    finally:
        subprocess.run(["git", "-C", str(copie), "worktree", "remove", "--force", str(avant / "code")], capture_output=True, timeout=120)
        shutil.rmtree(avant, ignore_errors=True)
    return ""
