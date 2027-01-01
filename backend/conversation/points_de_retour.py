"""Un point de retour par tour : l'état du dossier avant que l'agent n'y touche.

Dépôt git **à part** (`git --git-dir` hors du projet) : le projet n'a pas besoin
d'être un dépôt, et son historique n'est jamais touché. L'écart entre deux points
est aussi la preuve de livraison du tour : ce qui a changé se lit sur le disque,
pas dans le texte du modèle. Idée reprise des « checkpoints » de Cline.

Ne couvre que le dossier du projet, pas les dossiers de dépendances ni de build,
et aucun effet de bord d'une commande (paquet installé, service relancé).
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

from backend.core import etat

logger = logging.getLogger(__name__)

EXCLUS = (".hermes", ".git", "node_modules", "dist", "build", ".next", ".venv", "venv",
          "__pycache__", ".cache", "target")
#: Au-delà, `git add` d'un dossier inconnu pourrait geler le tour : pas de point.
DELAI_GIT_S = 30
MAX_LISTE = 200


def _depot(racine: str) -> Path:
    empreinte = hashlib.sha256(str(Path(racine).resolve()).encode()).hexdigest()[:16]
    return etat.chemin("points-de-retour", empreinte)


def _git(racine: str, *arguments: str, verifier: bool = True) -> str:
    depot = _depot(racine)
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(depot), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "Hermes OS", "GIT_AUTHOR_EMAIL": "hermes@local",
           "GIT_COMMITTER_NAME": "Hermes OS", "GIT_COMMITTER_EMAIL": "hermes@local"}
    fini = subprocess.run(["git", f"--git-dir={depot}", f"--work-tree={racine}", *arguments],
                          cwd=racine, env=env, capture_output=True, text=True, timeout=DELAI_GIT_S,
                          check=False, encoding="utf-8", errors="replace")
    if verifier and fini.returncode != 0:
        raise RuntimeError(fini.stderr.strip() or f"git {arguments[0]} : code {fini.returncode}")
    return fini.stdout


def _pret(racine: str) -> None:
    depot = _depot(racine)
    if not (depot / "HEAD").exists():
        depot.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "--quiet", "--bare", str(depot)], capture_output=True,
                       timeout=DELAI_GIT_S, check=True)
        _git(racine, "config", "core.bare", "false")
        _git(racine, "config", "core.autocrlf", "false")
        _git(racine, "config", "core.quotePath", "false")
    (depot / "info").mkdir(exist_ok=True)
    (depot / "info" / "exclude").write_text("\n".join(f"{n}/" for n in EXCLUS) + "\n", encoding="utf-8")


def poser(racine: str, libelle: str = "tour") -> str:
    """L'identifiant du point posé, `""` s'il n'a pas pu l'être : ne bloque jamais un tour."""
    if not racine or not Path(racine).is_dir():
        return ""
    try:
        _pret(racine)
        _git(racine, "add", "-A", ".")
        _git(racine, "commit", "--quiet", "--allow-empty", "--no-verify", "-m", libelle)
        return _git(racine, "rev-parse", "HEAD").strip()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        logger.warning("point de retour non posé pour %s", racine, exc_info=True)
        return ""


def ecart(racine: str, point: str) -> dict[str, Any]:
    """Ce qui a changé sur le disque depuis `point`, relevé maintenant.

    `deplaces` nomme en plus les paires (ancien, nouveau chemin) au contenu **identique** : douze factures
    rangées par mois s'affichaient « 12 fichiers créés, 12 fichiers supprimés » (2027-01-01). Les deux bouts
    restent dans `crees` et `supprimes`, que d'autres lisent comme la liste des chemins touchés."""
    vide: dict[str, Any] = {"crees": [], "modifies": [], "supprimes": [], "deplaces": [], "tronque": False}
    if not point:
        return vide
    try:
        _git(racine, "add", "-A", ".")
        lignes = _git(racine, "diff", "--cached", "--name-status", "--find-renames=100%", point).splitlines()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        logger.warning("écart du tour non relevé pour %s", racine, exc_info=True)
        return vide
    cles = {"A": "crees", "M": "modifies", "D": "supprimes"}
    for ligne in lignes:
        etat_git, _, chemin = ligne.partition("\t")
        if etat_git[:1] == "R":
            ancien, _, nouveau = chemin.partition("\t")
            vide["supprimes"].append(ancien)
            vide["crees"].append(nouveau)
            vide["deplaces"].append([ancien, nouveau])
            continue
        if etat_git[:1] in cles:
            vide[cles[etat_git[:1]]].append(chemin)
    total = sum(len(vide[c]) for c in cles.values())
    if total > MAX_LISTE:
        vide["tronque"] = True
        for cle in cles.values():
            vide[cle] = vide[cle][:MAX_LISTE // 3]
        vide["deplaces"] = [p for p in vide["deplaces"] if p[0] in vide["supprimes"] and p[1] in vide["crees"]]
    vide["total"] = total
    return vide


def revenir(racine: str, point: str) -> dict[str, Any]:
    """Remet le dossier dans l'état de `point`, après un point de sécurité : revenir s'annule."""
    if not all(c in "0123456789abcdef" for c in point) or len(point) != 40:
        raise ValueError("point de retour invalide")
    secours = poser(racine, "avant retour")
    if not secours:
        raise RuntimeError("point de sécurité impossible : rien n'a été touché")
    _git(racine, "cat-file", "-e", f"{point}^{{commit}}")
    ajoutes = _git(racine, "diff", "--name-only", "--diff-filter=A", "--no-renames", point, secours).splitlines()
    _git(racine, "checkout", "--quiet", point, "--", ".")
    base = Path(racine).resolve()
    for relatif in ajoutes:
        cible = (base / relatif).resolve()
        if cible.is_relative_to(base) and cible.is_file():
            cible.unlink()
    return {"point": point, "secours": secours, "retires": len(ajoutes)}
