"""Ce qu'un `@` peut citer dans le chat : les fichiers du projet lié et des dossiers ouverts, et, depuis le 2026-12-24, les films du
Studio, les travaux de l'Atelier et les modèles.

L'agent lit très bien `src/main.py`, à condition que l'opérateur sache l'écrire. La liste vient de git quand il y en a un
(elle suit `.gitignore`), d'un parcours borné sinon : `node_modules` proposé avant le fichier cherché ne sert à personne.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

FICHIERS_MAX = 20_000
GARDE_S = 30.0
_IGNORES = {"node_modules", "__pycache__", "venv", ".venv", "dist", "build", "target", ".next"}
_memoire: dict[str, tuple[float, list[str]]] = {}


def _parcourir(racine: Path) -> list[str]:
    trouves: list[str] = []
    for dossier, sous, fichiers in os.walk(racine):
        sous[:] = sorted(d for d in sous if d not in _IGNORES and not d.startswith("."))
        base = os.path.relpath(dossier, racine).replace(os.sep, "/")
        trouves += [f if base == "." else f"{base}/{f}" for f in fichiers if not f.startswith(".")]
        if len(trouves) >= FICHIERS_MAX:
            break
    return trouves[:FICHIERS_MAX]


def _fichiers(racine: str) -> list[str]:
    maintenant = time.monotonic()
    connu = _memoire.get(racine)
    if connu and maintenant - connu[0] < GARDE_S:
        return connu[1]
    from backend.security import git_sur

    liste: list[str] = []
    if (Path(racine) / ".git").exists():
        try:
            r = subprocess.run(["git", "-C", racine, "ls-files", "--cached", "--others", "--exclude-standard"],
                               env=git_sur.environnement(racine), capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace")
            liste = r.stdout.splitlines()[:FICHIERS_MAX] if r.returncode == 0 else []
        except (OSError, subprocess.SubprocessError, git_sur.DepotPiege):
            liste = []
    liste = liste or _parcourir(Path(racine))
    _memoire[racine] = (maintenant, liste)
    return liste


def _rang(chemin: str, cherche: str) -> tuple[int, int] | None:
    """Le nom du fichier d'abord, puis le chemin, puis les lettres dans l'ordre (`cnvctr` trouve `conversation-center`)."""
    bas, nom = chemin.lower(), chemin.rsplit("/", 1)[-1].lower()
    if nom.startswith(cherche):
        return (0, len(chemin))
    if cherche in nom:
        return (1, len(chemin))
    if cherche in bas:
        return (2, len(chemin))
    reste = iter(nom)
    return (3, len(chemin)) if all(c in reste for c in cherche) else None


def chercher(cherche: str, racine_du_projet: str = "", *, limite: int = 12) -> list[dict[str, str]]:
    from backend.security import dossiers_lecture

    q = cherche.strip().lower()
    trouves: list[tuple[tuple[int, int, int], dict[str, str]]] = []
    lieux = [(racine_du_projet, "")] if racine_du_projet else []
    lieux += [(d["chemin"], d["nom"]) for d in dossiers_lecture.lister() if d["present"]]
    for ordre, (racine, nom) in enumerate(lieux):
        for chemin in _fichiers(racine):
            rang = _rang(chemin, q) if q else (chemin.count("/"), len(chemin))
            if rang is not None:
                # Relatif dans le projet (là où l'agent travaille), entier ailleurs : c'est ce qu'il saura ouvrir.
                trouves.append(((rang[0], ordre, rang[1]), {
                    "nom": chemin.rsplit("/", 1)[-1], "chemin": chemin, "lieu": nom,
                    "insertion": chemin if not nom else f"{racine}/{chemin}"}))
    trouves.sort(key=lambda t: t[0])
    return [t[1] for t in trouves[:limite]]


# ── Les objets de Hermes OS (2026-12-24) ─────────────────────────────────
#
# « Suspends le travail du tri » oblige l'agent à deviner lequel. Citer l'objet lui donne l'identifiant que `cockpit_do` attend.


def _films() -> list[dict[str, str]]:
    from backend.studio import emplacements

    racine = emplacements.sous(emplacements.PROJETS)
    noms = sorted(n for n in os.listdir(racine) if not n.startswith(".") and os.path.isdir(os.path.join(racine, n)))
    return [{"nom": n, "chemin": "", "lieu": "Film du Studio", "insertion": f"le film « {n} »", "genre": "film"} for n in noms]


def _travaux() -> list[dict[str, str]]:
    from backend.factory import service

    return [{"nom": str(t["titre"])[:70], "chemin": str(t["id"]), "lieu": "Travail de l'Atelier",
             "insertion": f"le travail {t['id']} (« {str(t['titre'])[:60]} »)", "genre": "travail"}
            for t in service.orchestrateur().store.lister(limite=60)]


def _modeles() -> list[dict[str, str]]:
    from backend.model_intelligence.routes import handle_get_performance

    return [{"nom": str(m["id"]), "chemin": "", "lieu": "Modèle", "insertion": f"le modèle {m['id']}", "genre": "modele"}
            for m in ((handle_get_performance("").get("data") or {}).get("models") or [])]


_objets: dict[str, tuple[float, list[dict[str, str]]]] = {}


def objets(cherche: str, *, limite: int = 5) -> list[dict[str, str]]:
    """Seulement quand un nom est tapé : un `@` nu propose des fichiers, comme avant."""
    q = cherche.strip().lower()
    if not q:
        return []
    maintenant, trouves = time.monotonic(), []
    for ordre, (nom, source) in enumerate((("films", _films), ("travaux", _travaux), ("modeles", _modeles))):
        connu = _objets.get(nom)
        if not connu or maintenant - connu[0] > GARDE_S:
            try:
                connu = (maintenant, source())
            except Exception:  # noqa: BLE001 - une source absente n'enlève pas les autres
                connu = (maintenant, [])
            _objets[nom] = connu
        for o in connu[1]:
            titre = o["nom"].lower()
            if q in titre or q in o["chemin"].lower():
                trouves.append(((0 if titre.startswith(q) else 1, ordre, len(titre)), o))
    trouves.sort(key=lambda t: t[0])
    return [o for _, o in trouves[:limite]]
