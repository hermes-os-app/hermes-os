"""Mettre Hermes Agent à jour d'une release à une autre (2026-10-16).

## Pourquoi pas `hermes update`

Il ne sait suivre qu'une branche, `main` par défaut, et l'installation est
détachée sur une release : le 2026-10-16, il annonçait 13 611 commits de
retard sur la dernière release publiée. On passe donc par le tag, et on
refait à la main ce que `hermes update` fait après son `git pull` :
dépendances `.[all]` par son `uv`, puis `hermes config migrate`.

## L'ordre, et le retour arrière

    modifié ? → refus (rien n'est jeté)
    → `config check` AVANT (référence) → sauvegarde : `hermes backup --quick`
      + copie de config.yaml et .env → checkout du tag → dépendances
      → `config migrate` → validation → sinon retour au commit de départ,
      dépendances et configuration d'avant

La validation ne demande pas que l'agent soit parfait, mais qu'il ne
régresse pas : `config check` qui passait avant doit passer après. Plus
une session ouverte par le chemin du chat (`ouvrir_une_session`), et
l'import des deux points d'entrée que Hermes OS utilise vraiment
(`acp_adapter.entry` pour le harnais, `cli.py` pour le mode jetable) et la
version annoncée par le checkout.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from backend.core.venvs import python_de_l_agent
from backend.maj.composants import racine_agent, version_agent_installee

logger = logging.getLogger("hermes_os.maj.agent")

Journal = Callable[[str], None]


class MajAgentImpossible(RuntimeError):
    """Refus avant toute modification."""


def _run(cmd: list[str], cwd: Path, timeout: float = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")


def _ok(r: subprocess.CompletedProcess) -> bool:
    return r.returncode == 0


def _fin(r: subprocess.CompletedProcess) -> str:
    return ((r.stderr or "") + (r.stdout or "")).strip()[-400:]


def _uv(racine: Path) -> str:
    candidat = racine.parent / "bin" / "uv"
    return str(candidat) if candidat.is_file() else (shutil.which("uv") or "")


def installer_dependances(racine: Path, journal: Journal) -> None:
    uv, python = _uv(racine), str(python_de_l_agent(racine))
    if not (racine / "venv").is_dir():
        # L'agent gère lui-même cet environnement-là : y écrire par `uv pip` le ferait refuser au démarrage suivant.
        r = _run([python, "-m", "pm.cli", "install"], racine)
        if not _ok(r):
            raise RuntimeError("dépendances non installées : " + _fin(r))
        return
    if not uv:
        raise RuntimeError("uv introuvable (ni ~/.hermes/bin/uv ni sur le PATH)")
    r = _run([uv, "pip", "install", "--python", python, "-e", ".[all]"], racine)
    if not _ok(r):
        # Même repli que `hermes update` : un extra cassé sur cette machine
        # ne doit pas priver l'agent de son cœur.
        journal("dépendances .[all] en échec, repli sur le cœur seul : " + _fin(r)[-160:])
        r = _run([uv, "pip", "install", "--python", python, "-e", "."], racine)
        if not _ok(r):
            raise RuntimeError("dépendances non installées : " + _fin(r))


def _config_check(hermes: str, racine: Path) -> bool:
    return _ok(_run([hermes, "config", "check"], racine, timeout=120))


def ouvrir_une_session(racine: Path) -> tuple[bool, str]:
    """Une vraie session par le chemin du chat, contre un faux modèle. La 1.1.0 avait perdu le serveur du chat alors que
    `acp_adapter.entry` s'importait toujours : seul un tour complet le montre (2026-12-26). Le faux modèle demande d'écrire un fichier, relu sur le disque. Un processus à part, la carte n'est pas touchée."""
    depot = Path(__file__).resolve().parents[2]
    r = _run([sys.executable, str(depot / "packaging" / "windows" / "essai_agent.py"), str(racine)], depot, timeout=400)
    return _ok(r), _fin(r)


def valider(racine: Path, tag: str, *, check_avant: bool, hermes: str,
            session: Callable[[Path], tuple[bool, str]] = ouvrir_une_session) -> tuple[bool, str]:
    python = str(python_de_l_agent(racine))
    installee = version_agent_installee(racine)
    if installee != tag:
        return False, f"le checkout annonce {installee or 'rien'} au lieu de {tag}"
    r = _run([python, "-c", "import acp_adapter.entry"], racine, timeout=120)
    if not _ok(r):
        return False, "acp_adapter.entry ne s'importe plus : " + _fin(r)
    r = _run([python, str(racine / "cli.py"), "--help"], racine, timeout=120)
    if not _ok(r):
        return False, "cli.py --help échoue : " + _fin(r)
    if check_avant and not _config_check(hermes, racine):
        return False, "`hermes config check` passait avant la mise à jour et échoue après"
    ok, dit = session(racine)
    if not ok:
        return False, "aucune session ne répond, ou ses outils ne travaillent pas, avec cette version : " + dit
    return True, f"{tag} : une session répond et écrit un fichier, CLI importable, configuration sans régression"


def mettre_a_jour(tag: str, journal: Journal, *, racine: Optional[Path] = None,
                  dossier_sauvegarde: Optional[Path] = None, hermes: Optional[str] = None,
                  session: Callable[[Path], tuple[bool, str]] = ouvrir_une_session) -> str:
    """Rend un résumé, ou lève. Après un échec de validation, le retour
    arrière est fait avant de lever."""
    racine = racine or racine_agent()
    hermes = hermes or shutil.which("hermes") or str(Path.home() / ".local" / "bin" / "hermes")
    git = lambda *a: _run(["git", *a], racine, timeout=300)  # noqa: E731

    sale = git("status", "--porcelain", "--untracked-files=no").stdout.strip()
    if sale:
        raise MajAgentImpossible("checkout de l'agent modifié, rien n'est jeté : " + sale.replace("\n", ", "))
    if not _ok(git("rev-parse", "--verify", f"refs/tags/{tag}")):
        raise MajAgentImpossible(f"release {tag} absente du checkout (git fetch --tags ?)")
    depart = git("rev-parse", "HEAD").stdout.strip()

    journal("contrôle de la configuration avant mise à jour")
    check_avant = _config_check(hermes, racine)

    horodatage = time.strftime("%Y%m%d-%H%M%S")
    dossier = (dossier_sauvegarde or racine.parent / "sauvegardes-hermes-os") / f"agent-{horodatage}"
    dossier.mkdir(parents=True, exist_ok=True)
    journal(f"sauvegarde de l'état de l'agent → {dossier}")
    r = _run([hermes, "backup", "--quick", "-o", str(dossier / "etat.zip"), "-l", f"avant-{tag}"], racine, timeout=600)
    if not _ok(r):
        raise MajAgentImpossible("sauvegarde de l'agent en échec, rien n'a été touché : " + _fin(r))
    for nom in ("config.yaml", ".env"):
        if (racine.parent / nom).is_file():
            shutil.copy2(racine.parent / nom, dossier / nom)

    def revenir(cause: str) -> None:
        journal(f"retour arrière : {cause}")
        git("checkout", "--quiet", "--detach", depart)
        for nom in ("config.yaml", ".env"):
            if (dossier / nom).is_file():
                shutil.copy2(dossier / nom, racine.parent / nom)
        try:
            installer_dependances(racine, journal)
        except Exception as exc:  # noqa: BLE001 — dit, jamais avalé
            raise RuntimeError(f"{cause} — code revenu à {depart[:10]} mais dépendances non "
                               f"réinstallées : {exc}. Sauvegarde : {dossier}") from exc

    try:
        journal(f"passage du code à {tag}")
        r = git("checkout", "--quiet", "--detach", tag)
        if not _ok(r):
            raise RuntimeError("checkout refusé : " + _fin(r))
        journal("installation des dépendances (.[all])")
        installer_dependances(racine, journal)
        journal("migration de la configuration")
        r = _run([hermes, "config", "migrate"], racine, timeout=300)
        if not _ok(r):
            raise RuntimeError("hermes config migrate en échec : " + _fin(r))
        journal("validation")
        ok, message = valider(racine, tag, check_avant=check_avant, hermes=hermes, session=session)
        if not ok:
            raise RuntimeError(message)
    except Exception as exc:  # noqa: BLE001
        revenir(str(exc))
        raise RuntimeError(f"revenu à {depart[:10]} : {exc}") from exc
    return f"{message}. Sauvegarde : {dossier}"
