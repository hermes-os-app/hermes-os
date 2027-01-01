"""La porte de fin : Hermes OS constate qu'un incrément est fini, au lieu d'attendre que l'agent le dise.

Carnet (fact_964a5dc0666f, 2026-10-30) : trois fois sur six (t4, t5, t6-1), les livrables étaient écrits et les tests verts,
puis l'agent relisait et revérifiait 25 à 40 min sans conclure, jusqu'à l'arrêt « sans écriture » — environ 2 h 20 de GPU
perdues sur 6 h 20 de rôles. Aider lance lui-même lint et tests après chaque édition ; SWE-agent refuse une édition qui ne
passe pas le linter : le harnais décide, pas le récit du modèle. Ici, quand les livrables d'une tâche sont présents et n'ont
pas bougé depuis `STABLE_S`, Hermes OS vérifie la syntaxe (sans rien exécuter du projet sur l'hôte) puis lance les tests du
projet dans l'atelier ; si tout passe, l'incrément est terminé et la session coupée.
"""
from __future__ import annotations

import json
import logging
import os
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

#: Livrables immobiles depuis ce délai : l'agent n'écrit plus ce fichier. Assez long pour qu'un second livrable en cours de
#: génération (~25 jetons/s sur le 27B, un fichier de 4 000 jetons ≈ 3 min) ne soit pas pris pour une fin : la porte
#: exige aussi que chaque livrable existe, et une génération en cours n'a pas encore écrit le sien.
#: *Amendé le 2026-11-06* : 120 s d'abord. La porte exige que tout soit là et que les tests passent, et une fin ratée ne coûte
#: qu'un contrôle : attendre plus longtemps ne protège rien, et chaque incrément payait deux minutes de vide.
STABLE_S = int(os.environ.get("HERMES_FACTORY_PORTE_STABLE_S", "45"))
TAILLE_MIN = 80
AVANCEMENT_CHEMINS = 40
AVANCEMENT_RAISON = 1500
_IGNORES = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
            ".ruff_cache", "dist", "build"}


def instantane(workspace: str) -> dict[str, tuple[float, int]]:
    """Chemin relatif → (mtime, taille), hors caches et atelier."""
    vu: dict[str, tuple[float, int]] = {}
    racine = Path(workspace)
    for dossier, sous, fichiers in os.walk(workspace):
        sous[:] = [s for s in sous if s not in _IGNORES]
        for f in fichiers:
            p = Path(dossier) / f
            try:
                st = p.stat()
            except OSError:
                continue
            vu[p.relative_to(racine).as_posix()] = (st.st_mtime, st.st_size)
    return vu


def mesure(avant: dict[str, tuple[float, int]], apres: dict[str, tuple[float, int]]) -> dict[str, list[str]]:
    return {"created": sorted(set(apres) - set(avant)),
            "modified": sorted(k for k in set(apres) & set(avant) if apres[k] != avant[k]),
            "deleted": sorted(set(avant) - set(apres))}


class _Html(HTMLParser):
    def error(self, message: str) -> None:  # pragma: no cover — HTMLParser ne lève plus en 3.10+
        raise ValueError(message)


def syntaxe(workspace: str, chemins: list[str]) -> list[str]:
    """Les erreurs de syntaxe des livrables. `compile` lit le source sans l'exécuter."""
    erreurs = []
    for rel in chemins:
        p = Path(workspace) / rel
        try:
            texte = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            erreurs.append(f"{rel} : illisible ({exc})")
            continue
        try:
            if p.suffix == ".py":
                compile(texte, rel, "exec", dont_inherit=True)
            elif p.suffix == ".json":
                json.loads(texte)
            elif p.suffix in (".html", ".htm"):
                _Html().feed(texte)
                if "<" not in texte:
                    erreurs.append(f"{rel} : aucune balise HTML")
        except SyntaxError as exc:
            erreurs.append(f"{rel}:{exc.lineno} : {exc.msg}")
        except ValueError as exc:
            erreurs.append(f"{rel} : {exc}")
    return erreurs


def runner(workspace: str) -> str:
    """Le lanceur de tests du projet, ou « » s'il n'en a pas encore."""
    racine = Path(workspace)
    try:
        pkg = json.loads((racine / "package.json").read_text(encoding="utf-8"))
        if (pkg.get("scripts") or {}).get("test"):
            return "npm_test"
    except (OSError, ValueError):
        pass
    for dossier, sous, fichiers in os.walk(workspace):
        sous[:] = [s for s in sous if s not in _IGNORES]
        if any(f.startswith("test_") and f.endswith(".py") or f.endswith("_test.py") for f in fichiers):
            return "pytest"
    return ""


def controler(workspace: str, livrables: list[str], projet_id: str = "", *,
              tester: Optional[Callable[..., dict[str, Any]]] = None,
              acceptation: Optional[Callable[[], dict[str, Any]]] = None) -> dict[str, Any]:
    """`pret` : tous les livrables sont là ; `ok` : syntaxe et tests passent ; `raison` : ce qui ne va pas.
    `acceptation`, quand la tâche a des tests d'acceptation, décide seule : c'est la définition de « fini »."""
    absents = [l for l in livrables
               if not (Path(workspace) / l).is_file() or (Path(workspace) / l).stat().st_size < TAILLE_MIN]
    if absents:
        return {"pret": False, "ok": False, "raison": "livrables absents : " + ", ".join(absents)}
    erreurs = syntaxe(workspace, livrables)
    if erreurs:
        return {"pret": True, "ok": False, "raison": "syntaxe invalide : " + " ; ".join(erreurs)[:1500], "tests": None}
    if acceptation is not None:
        res = acceptation()
        if res.get("ran"):
            if res.get("passed"):
                return {"pret": True, "ok": True, "tests": res, "raison": ""}
            return {"pret": True, "ok": False, "tests": res,
                    "raison": f"tests d'acceptation en échec :\n{str(res.get('output', ''))[-1500:]}"}
    lanceur = runner(workspace)
    tests = None
    if lanceur:
        if tester is None:
            from backend.factory import atelier

            tester = atelier.tester if atelier.actif(workspace) else None
        if tester is not None:
            tests = tester(workspace, lanceur, projet_id or None)
    if tests and tests.get("ran") and not tests.get("passed"):
        return {"pret": True, "ok": False, "tests": tests,
                "raison": f"tests en échec ({lanceur}) :\n" + str(tests.get("output", ""))[-1500:]}
    if tests and tests.get("environnement"):
        # Un atelier qui ne se prépare pas n'est pas la faute de l'incrément : la porte ne conclut pas.
        return {"pret": True, "ok": False, "tests": tests, "raison": f"atelier : {tests.get('reason', '')}"}
    return {"pret": True, "ok": True, "tests": tests, "raison": ""}


def noter_avancement(workspace: str, role: str, avant: dict[str, tuple[float, int]],
                     verdict: Optional[dict[str, Any]] = None) -> None:
    """Pose ce que le disque montre dans `.hermes/avancement.md`, relu après une compaction.

    Le résumé d'une compaction vient du modèle et ne garde pas ce qui est mesuré : depuis le 2026-11-01, 9 sessions sur 36
    du constructeur Q3 (fenêtre 64k) ont compacté, jusqu'à 5 fois et 100 s chacune en médiane, puis relu les mêmes
    fichiers. Tiel, à 262k, n'a jamais compacté. Aucune ligne n'y vient du modèle ; ne pas écrire n'arrête rien."""
    faits = mesure(avant, instantane(workspace))
    lignes = [f"# Avancement mesuré par Hermes OS ({role})", "",
              "Ce que le disque montre, pas ce que l'agent a raconté."]
    for titre, cle in (("Créés", "created"), ("Modifiés", "modified"), ("Supprimés", "deleted")):
        chemins = faits.get(cle) or []
        if chemins:
            lignes.append(f"{titre} depuis le début du rôle : " + ", ".join(chemins[:AVANCEMENT_CHEMINS]))
    tests = (verdict or {}).get("tests") or {}
    if tests.get("ran"):
        lignes.append(f"Derniers tests : {tests.get('verts', '?')} verts, {tests.get('rouges', '?')} rouges.")
    if verdict and verdict.get("raison"):
        lignes += ["", "Reste à régler :", str(verdict["raison"])[-AVANCEMENT_RAISON:]]
    cible = Path(workspace) / ".hermes" / "avancement.md"
    try:
        cible.parent.mkdir(exist_ok=True)
        provisoire = cible.with_suffix(".tmp")
        provisoire.write_text("\n".join(lignes) + "\n", encoding="utf-8")
        provisoire.replace(cible)  # l'agent peut le lire à tout instant : jamais à moitié écrit
    except OSError:
        logger.debug("avancement non écrit dans %s", workspace, exc_info=True)


def verification(avant: dict[str, tuple[float, int]], apres: dict[str, tuple[float, int]],
                 verdict: dict[str, Any]) -> dict[str, Any]:
    """La vérification d'un incrément conclu par la porte, dans la forme de `mission.verification`."""
    v: dict[str, Any] = {"verified": True, "measured": True, "porte_de_fin": True, **mesure(avant, apres)}
    if verdict.get("tests"):
        v["tests"] = verdict["tests"]
    return v
