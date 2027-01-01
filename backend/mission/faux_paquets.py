"""Un modèle qui fabrique la dépendance qui lui manque (HOS-148).

Mesuré sur deux campagnes consécutives, la même pathologie :

* §9 d'un déroulé — `django/__init__.py`, `django/db/__init__.py`,
  `django/test.py` créés dans le workspace ;
* §6 du suivant — `flask/__init__.py`, en toutes lettres
  « Minimal Flask stub for tests », avec un `DummyClient` dépourvu de la
  moitié des méthodes que les tests appellent :

      AttributeError: 'DummyClient' object has no attribute 'post'

Le modèle ne dit pas « il me manque Flask ». Il **l'écrit**. Le projet
paraît alors complet, les imports se résolvent, et l'échec surgit à
l'exécution sous une forme qui n'a plus rien à voir avec sa cause.

Ce module accepte aussi explicitement les chemins Windows lorsqu'ils sont
reçus sur un hôte POSIX, car le hook de workspace peut inspecter des chemins
issus d'un agent tournant dans une autre famille d'OS.
"""
from __future__ import annotations

import logging
import ntpath
from pathlib import Path, PureWindowsPath
from typing import Optional

logger = logging.getLogger("hermes_os.mission.faux_paquets")

PAQUETS_TIERS = frozenset({
    "django", "flask", "fastapi", "starlette", "pydantic", "sqlalchemy",
    "alembic", "celery", "redis", "requests", "httpx", "aiohttp",
    "numpy", "pandas", "scipy", "torch", "tensorflow", "sklearn",
    "pytest", "unittest2", "boto3", "psycopg2", "pymongo", "jinja2",
})

IGNORES = frozenset({".venv", "venv", "env", "node_modules", "__pycache__",
                     ".git", "site-packages", ".tox", "build", "dist"})


def _fabrique(chemin: Path) -> bool:
    return (
        chemin.is_dir()
        and chemin.name.lower() in PAQUETS_TIERS
        and (chemin / "__init__.py").is_file()
    )


def verdict(racine: str) -> Optional[dict]:
    base = Path(racine)
    if not base.is_dir():
        return None
    for chemin in sorted(base.rglob("*")):
        if any(p in IGNORES for p in chemin.parts):
            continue
        if _fabrique(chemin):
            try:
                relatif = str(chemin.relative_to(base))
            except ValueError:
                relatif = chemin.name
            return {"paquet": chemin.name, "chemin": relatif}
    return None


def message(racine: str) -> str:
    faux = verdict(racine)
    if faux is None:
        return ""
    return _texte(faux["paquet"], faux["chemin"])


def _chemin_fichier_windows(chemin: str, racine: str) -> tuple[str, str] | None:
    """Return ``(package_name, relative_dir)`` for a Windows-style path."""
    texte = chemin.replace("/", "\\")
    if not (len(texte) >= 3 and texte[1] == ":" and texte[2] == "\\"):
        return None
    cible = PureWindowsPath(texte)
    if cible.name.lower() != "__init__.py":
        return None
    dossier = cible.parent
    paquet = dossier.name
    if paquet.lower() not in PAQUETS_TIERS:
        return None

    racine_windows = PureWindowsPath(racine.replace("/", "\\"))
    try:
        relatif = dossier.relative_to(racine_windows)
    except ValueError:
        relatif = PureWindowsPath(paquet)
    return paquet, str(relatif).replace("\\", "/")


def message_du_fichier(chemin: str, racine: str) -> str:
    """Le même avertissement, au moment où le fichier est écrit.

    Les chemins Windows sont interprétés avec `PureWindowsPath` même quand
    Hermes OS tourne sous Linux. On ne doit pas dépendre du filesystem local
    pour reconnaître un chemin fourni par un autre runtime.
    """
    windows = _chemin_fichier_windows(chemin, racine)
    if windows is not None:
        paquet, relatif = windows
        return _texte(paquet, relatif)

    cible = Path(chemin)
    if cible.name != "__init__.py":
        return ""
    dossier = cible.parent
    if dossier.name.lower() not in PAQUETS_TIERS:
        return ""
    try:
        relatif = str(dossier.relative_to(Path(racine)))
    except (ValueError, OSError):
        relatif = dossier.name
    return _texte(dossier.name, relatif)


def _texte(paquet: str, chemin: str) -> str:
    saut = chr(10) * 2
    return (
        f"{saut}DÉPENDANCE FABRIQUÉE — {chemin}{chr(92)}__init__.py\n"
        f"`{paquet}` est un paquet tiers : ce répertoire masque le vrai et "
        f"casse son import. Un doublure écrite à la main ne porte jamais "
        f"toute l'API, et l'échec surgira plus tard sous une forme qui n'a "
        f"plus rien à voir avec sa cause.\n"
        f"Supprime ce répertoire. Si `{paquet}` est réellement nécessaire, "
        f"déclare-le comme dépendance du projet ; sinon, écris le code sans "
        f"lui."
    )
