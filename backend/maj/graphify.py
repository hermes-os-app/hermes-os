"""Graphify et Obsidian dans le centre de mises à jour (2026-12-31).

Les deux manquaient : Graphify était figé en 0.9.112 pendant que 0.9.139 était publié, et personne ne le disait.

**Graphify** construit les cartes du coffre et du code. Une version neuve est posée à part et doit refaire une carte des mêmes
fichiers que l'ancienne, sans en perdre, puis répondre à une question, avant de prendre la place. Celle qui marchait revient si la
bascule échoue.

**Obsidian** n'est qu'annoncé : le système l'installe, et Hermes OS ne lit que les fichiers du coffre.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import tomllib
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from backend.maj.composants import GRAPHIFY, INSTALLATION, NOMS, OBSIDIAN, EtatComposant, _executer

PYPI = "https://pypi.org/pypi/graphifyy/json"
VERSIONS_OBSIDIAN = "https://api.github.com/repos/obsidianmd/obsidian-releases/releases/latest"
#: Une carte qui perd plus que cela des mêmes fichiers a perdu du contenu, pas changé d'avis.
PART_GARDEE = 0.9
_NUMERO = re.compile(r"\d+(?:\.\d+){1,3}")


def cle(version: str) -> tuple[int, ...]:
    m = _NUMERO.search(version or "")
    return tuple(int(x) for x in m[0].split(".")) if m else ()


def _json(adresse: str) -> dict:
    requete = urllib.request.Request(adresse, headers={"User-Agent": "HermesOS", "Accept": "application/json"})
    with urllib.request.urlopen(requete, timeout=30) as r:
        return json.load(r)


def _derniere_graphify() -> str:
    return str(_json(PYPI)["info"]["version"])


def _derniere_obsidian() -> str:
    return str(_json(VERSIONS_OBSIDIAN)["tag_name"]).lstrip("v")


def _version_de(programme: Path) -> str:
    try:
        m = _NUMERO.search(_executer([str(programme), "--version"]).stdout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return m[0] if m else ""


def version_installee() -> str:
    from backend.installation import carte

    prog = carte.programme()
    return _version_de(prog) if prog else ""


def verifier(*, derniere: Callable[[], str] = _derniere_graphify) -> EtatComposant:
    e = EtatComposant(GRAPHIFY, NOMS[GRAPHIFY], verifie_le=time.time())
    installee = version_installee()
    if not installee:
        e.installee, e.bloque = "absent", "Graphify n'est pas installé"
        return e
    e.installee = installee
    try:
        e.disponible = derniere()
    except Exception as exc:  # noqa: BLE001 — dit, jamais avalé
        e.erreur = f"pypi.org injoignable ou illisible : {exc}"
        return e
    e.a_jour = cle(installee) >= cle(e.disponible)
    if not e.a_jour:
        e.details.append("essayé sur les mêmes fichiers que la version en place avant de la remplacer")
    return e


# ── Obsidian ─────────────────────────────────────────────────────────

def _pacman(option: str) -> str:
    if not shutil.which("pacman"):
        return ""
    r = _executer(["pacman", option, "obsidian"])
    m = re.search(r"^Version\s*:\s*(\S+)|^obsidian (\S+)", r.stdout, re.MULTILINE) if r.returncode == 0 else None
    return (m[1] or m[2]).rsplit("-", 1)[0] if m else ""


def verifier_obsidian(*, paquet: Callable[[str], str] = _pacman, derniere: Callable[[], str] = _derniere_obsidian) -> EtatComposant:
    """« Prête » veut dire que le système peut l'installer. Une version publiée que ses dépôts n'ont pas encore est seulement dite."""
    e = EtatComposant(OBSIDIAN, NOMS[OBSIDIAN], verifie_le=time.time(), annonce=True)
    e.installee = paquet("-Q")
    if not e.installee:
        e.installee = "non géré par le système"
        return e
    depots = paquet("-Si") or e.installee
    e.a_jour = cle(e.installee) >= cle(depots)
    e.disponible = e.installee if e.a_jour else depots
    if not e.a_jour:
        e.details.append("s'installe avec la mise à jour du système (Omarchy)")
    try:
        if cle(publiee := derniere()) > cle(depots):
            e.details.append(f"{publiee} est publiée, pas encore dans les dépôts du système")
    except Exception as exc:  # noqa: BLE001
        e.details.append(f"dernière version publiée inconnue : {exc}")
    return e


# ── La mise à jour ───────────────────────────────────────────────────

def _recu_uv(prog: Path) -> Optional[list[str]]:
    """Les options choisies à l'installation par `uv tool` (`mcp`, `watch`…). `None` : ce n'est pas `uv` qui l'a posé."""
    recu = prog.resolve().parent.parent / "uv-receipt.toml"
    try:
        exigences = tomllib.loads(recu.read_text(encoding="utf-8"))["tool"]["requirements"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return None
    return next((list(x.get("extras") or []) for x in exigences if x.get("name") == "graphifyy"), [])


def _exigence(version: str, options: list[str]) -> str:
    return f"graphifyy{'[' + ','.join(options) + ']' if options else ''}=={version}"


def _faire(cmd: list[str], quoi: str, *, cwd: Optional[Path] = None, env: Optional[dict] = None, delai: float = 900) -> str:
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=delai, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"{quoi} : {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _matiere(dossier: Path) -> Path:
    """Toujours les mêmes fichiers pour les deux versions : une copie du code des mises à jour, rien de personnel."""
    source = dossier / "source"
    shutil.copytree(INSTALLATION / "backend" / "maj", source, ignore=shutil.ignore_patterns("__pycache__"))
    return source


def _carte(prog: Path, source: Path, sortie: Path) -> int:
    env = {**os.environ, "GRAPHIFY_OUT": str(sortie), "GRAPHIFY_NO_TIPS": "1", "GRAPHIFY_NO_CTA": "1", "PYTHONUTF8": "1", "PYTHONSAFEPATH": "1"}
    sortie.mkdir(parents=True)
    _faire([str(prog), "update", "."], "la carte ne se construit pas", cwd=source, env=env, delai=180)
    graphe = sortie / "graph.json"
    noeuds = len(json.loads(graphe.read_text(encoding="utf-8")).get("nodes") or [])
    if not _faire([str(prog), "query", "mise a jour", "--budget", "300", "--graph", str(graphe)], "la carte ne répond pas",
                  cwd=source, env=env, delai=60).strip():
        raise RuntimeError("la carte ne répond rien à une question")
    return noeuds


def essayer(ancien: Path, nouveau: Path, dossier: Path) -> str:
    source = _matiere(dossier)
    avant, apres = _carte(ancien, source, dossier / "avant"), _carte(nouveau, source, dossier / "apres")
    if not apres or apres < avant * PART_GARDEE:
        raise RuntimeError(f"la nouvelle version ne retient que {apres} éléments sur {avant} des mêmes fichiers")
    return f"{apres} éléments cartographiés, {avant} avant"


def _poser(prog: Path, options: Optional[list[str]], version: str) -> None:
    if options is None:
        python = prog.parent / ("python.exe" if os.name == "nt" else "python")
        _faire([str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-input", _exigence(version, [])], "pose refusée")
        return
    _faire(["uv", "tool", "install", "--force", _exigence(version, options)], "pose refusée")


def mettre_a_jour(cible: str, noter: Callable[[str], None]) -> str:
    from backend.core.etat import racine
    from backend.installation import carte

    prog = carte.programme()
    avant = version_installee()
    if prog is None or not avant:
        raise RuntimeError("Graphify n'est pas installé")
    options = _recu_uv(prog)
    dossier = racine() / "graphify-essai"
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    try:
        noter(f"Graphify {cible} posé à part, à côté de {avant}")
        venv = dossier / "venv"
        import sys

        _faire([sys.executable, "-m", "venv", str(venv)], "dossier d'essai refusé")
        bacs = venv / ("Scripts" if os.name == "nt" else "bin")
        _faire([str(bacs / "python"), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-input",
                _exigence(cible, options or [])], "téléchargement refusé")
        noter("essai sur les mêmes fichiers que la version en place")
        constat = essayer(prog, bacs / "graphify", dossier)
        noter(f"essai réussi : {constat} ; bascule")
        try:
            _poser(prog, options, cible)
            if (servie := version_installee()) != cible:
                raise RuntimeError(f"version servie {servie or 'illisible'}, attendue {cible}")
        except Exception as exc:
            _poser(prog, options, avant)
            raise RuntimeError(f"{exc} ; Graphify {avant} remis en place") from exc
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
    return f"Graphify {avant} → {cible} : {constat}"
