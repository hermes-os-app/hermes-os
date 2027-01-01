"""Ce qu'un outil sait prouver n'est pas demandé à un modèle : l'analyse statique passe avant les revues.

Jusqu'au 2026-11-11 les revues cherchaient tout à la main. m9 du 2026-11-07 : la revue de sécurité a passé 841 s, dont
quatre réflexions de 12 000 à 21 000 caractères à chercher une faille dans un trieur de versions, pour un verdict de
2 007 caractères. Un nom jamais défini, un `eval`, une requête SQL construite par concaténation se lisent dans l'arbre
syntaxique en moins d'une seconde, sans erreur et sans GPU.

`ruff` lit le code, il ne l'exécute pas : il tourne sur l'hôte, dans l'environnement de Hermes OS, sans conteneur. Seules
des règles à faible bruit sont retenues, parce qu'un constat remis à un relecteur comme « exact » doit l'être : un nom
indéfini est un bug, une ligne trop longue n'en est pas un. Python seulement ; la syntaxe JavaScript est vérifiée à
l'écriture (`config/hooks/syntaxe_a_l_ecriture.py`).

Ce module ne juge pas le travail : il remet des mesures aux revues (segment « Changements mesurés ») et garde la revue de
sécurité quand il trouve de quoi l'occuper.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.factory.analyse_statique")

#: Des défauts, pas du style : chacun casse à l'exécution ou change le résultat.
REGLES_BUG = ("E9", "F632", "F811", "F821", "F822", "F823", "B006")
#: flake8-bandit, les règles qui nomment une faille plutôt qu'une habitude (`assert`, `random` et `subprocess` sans
#: `shell=True` n'y sont pas : ils remplissaient la liste sur tout script).
REGLES_SECURITE = ("S102", "S105", "S106", "S107", "S301", "S307", "S324", "S501", "S506", "S602", "S604", "S605",
                   "S608", "S701")
#: Ce que la porte qualité refuse sans relecteur (B3, 2026-11-14) : les défauts, et les failles dont le motif suffit à
#: conclure. Les secrets en dur (S105-S107) et md5 (S324) restent des constats remis aux revues : sur un script de démo,
#: `password = "test"` ou un md5 de somme de contrôle les déclenchaient sans faille, et une réparation forcée tournerait
#: en rond jusqu'aux reprises épuisées. S608 les rejoint le 2026-11-15 (banc v4b5) : ruff le lève sur tout `WHERE` assemblé
#: de fragments fixes et de `?`, le motif normal d'un filtre optionnel, et le constructeur ne savait pas le clore.
REGLES_BLOQUANTES = (*REGLES_BUG, "S102", "S301", "S307", "S501", "S506", "S602", "S604", "S605", "S701",
                     "syntaxe-js", "npm-audit-critique", "tsc-", "eslint-")
DELAI_S = 60
CONSTATS_MAX = 40
#: Les tests fabriquent des mots de passe et des requêtes exprès : y chercher une faille noie les vraies.
_TESTS = ("test_*.py", "*_test.py", "tests/*", "conftest.py")


def _ruff() -> str:
    # `which` connaît le « .exe » de Windows : cherché sans lui, ruff passait pour absent et rien n'était mesuré (2026-12-29).
    return shutil.which("ruff", path=str(Path(sys.executable).parent)) or shutil.which("ruff") or ""


def _syntaxe_js(racine: Path, chemins: list[str]) -> tuple[bool, list[dict[str, Any]]]:
    """`node --check` sur chaque script JavaScript modifié : il compile sans exécuter. Le crochet d'écriture
    (`syntaxe_a_l_ecriture.py`) ne voit que les écritures de l'agent, pas un fichier produit par un générateur."""
    cibles = [c for c in chemins if c.lower().endswith((".js", ".mjs", ".cjs")) and (racine / c).is_file()
              and "node_modules" not in Path(c).parts]
    node = shutil.which("node")
    if not cibles or not node:
        return False, []
    constats = []
    for c in cibles[:CONSTATS_MAX]:
        try:
            p = subprocess.run([node, "--check", c], cwd=racine, capture_output=True, text=True,  # noqa: S603
                               timeout=DELAI_S, encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("node --check %s impossible : %s", c, exc)
            continue
        if p.returncode != 0:
            ligne = next((int(m) for m in re.findall(rf"{re.escape(c)}:(\d+)", p.stderr)), 0)
            message = next((x for x in p.stderr.splitlines() if "Error" in x), p.stderr.strip()[-200:])
            constats.append({"fichier": c, "ligne": ligne, "regle": "syntaxe-js", "message": message[:200]})
    return True, constats


def analyser(workspace: str, chemins: list[str]) -> dict[str, Any]:
    """`{"ran", "outil", "bugs": [...], "securite": [...]}` pour les fichiers Python et JavaScript modifiés. `ran` faux :
    rien n'a été mesuré, et l'absence de constat ne vaut alors rien."""
    racine = Path(workspace)
    js_mesure, js_bugs = _syntaxe_js(racine, chemins)
    res = _analyser_python(racine, chemins)
    if not js_mesure:
        return res
    if not res.get("ran"):
        return {"ran": True, "outil": "node", "fichiers": 0, "bugs": js_bugs, "securite": []}
    return {**res, "outil": "ruff+node", "bugs": [*res["bugs"], *js_bugs][:CONSTATS_MAX]}


def avec_dependances(mesure: dict[str, Any], audit: dict[str, Any] | None,
                     chemins: list[str] | None = None) -> dict[str, Any]:
    """Joint l'audit des dépendances (`atelier.auditer`) à la mesure. Une faille npm critique devient un constat bloquant
    sur le manifeste ; les avis pip (pip-audit ne donne pas de gravité) sont remis aux revues, sans bloquer.

    Les erreurs de `tsc` et d'eslint, mesurées dans le même conteneur, sont des défauts bloquants, mais seulement sur les
    fichiers modifiés quand `chemins` est donné : dans un dépôt existant, une erreur ancienne n'est pas celle du travail."""
    if not audit or not audit.get("ran"):
        return mesure
    from backend.factory.atelier import SEVERITES_BLOQUANTES

    critiques = [{"fichier": f"{a['source']}/package.json".removeprefix("./"), "ligne": 0, "regle": "npm-audit-critique",
                  "message": f"{a['paquet']} : {a['titre']}" + (" (correctif disponible)" if a.get("correctif") else "")}
                 for a in audit.get("npm") or [] if a.get("severite") in SEVERITES_BLOQUANTES]
    autres = [{"fichier": a["source"], "ligne": 0, "regle": f"npm-audit-{a['severite']}", "message": a["paquet"]}
              for a in audit.get("npm") or [] if a.get("severite") not in SEVERITES_BLOQUANTES]
    autres += [{"fichier": a["source"], "ligne": 0, "regle": "pip-audit",
                "message": f"{a['paquet']} {a['version']} : {a['avis']}" + (f" (corrigé en {a['correctif']})" if a["correctif"] else "")}
               for a in audit.get("pip") or []]
    modifies = {c.replace("\\", "/").removeprefix("./") for c in chemins} if chemins is not None else None
    typage = [c for c in [*(audit.get("tsc") or []), *(audit.get("eslint") or [])]
              if modifies is None or c["fichier"] in modifies]
    base = mesure if mesure.get("ran") else {"ran": True, "outil": "audit", "fichiers": 0, "bugs": [], "securite": []}
    if typage:
        base = {**base, "bugs": [*(base.get("bugs") or []), *typage][:CONSTATS_MAX]}
    if audit.get("non_mesure"):
        base = {**base, "non_mesure": audit["non_mesure"]}
    return {**base, "securite": [*(base.get("securite") or []), *critiques, *autres][:CONSTATS_MAX],
            "dependances": {"npm": len(audit.get("npm") or []), "pip": len(audit.get("pip") or [])}}


def bloquants(mesure: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Les constats qui renvoient le travail en réparation sans attendre de relecteur."""
    if not mesure or not mesure.get("ran"):
        return []
    return [c for c in [*(mesure.get("bugs") or []), *(mesure.get("securite") or [])]
            if c["regle"].startswith(REGLES_BLOQUANTES)]


def _analyser_python(racine: Path, chemins: list[str]) -> dict[str, Any]:
    workspace = str(racine)
    cibles = [c for c in chemins if c.lower().endswith(".py") and (racine / c).is_file()]
    if not cibles:
        return {"ran": False, "raison": "aucun fichier Python modifié"}
    exe = _ruff()
    if not exe:
        return {"ran": False, "raison": "ruff absent de l'environnement de Hermes OS"}
    argv = [exe, "check", "--isolated", "--no-cache", "--quiet", "--exit-zero", "--output-format", "json",
            "--select", ",".join((*REGLES_BUG, *REGLES_SECURITE)),
            *[a for motif in _TESTS for a in ("--per-file-ignores", f"{motif}:S")], "--", *cibles]
    try:
        p = subprocess.run(argv, cwd=racine, capture_output=True, text=True, timeout=DELAI_S,  # noqa: S603
                           encoding="utf-8", errors="replace")
        bruts = json.loads(p.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("analyse statique de %s impossible : %s", workspace, exc)
        return {"ran": False, "raison": f"ruff n'a pas rendu : {type(exc).__name__}"}
    bugs, securite = [], []
    for d in bruts if isinstance(bruts, list) else []:
        code = str(d.get("code") or "E9")  # une erreur de syntaxe arrive sans code
        try:
            fichier = Path(str(d.get("filename") or "")).resolve().relative_to(racine.resolve()).as_posix()
        except ValueError:
            fichier = str(d.get("filename") or "")
        constat = {"fichier": fichier, "ligne": int((d.get("location") or {}).get("row") or 0), "regle": code,
                   "message": str(d.get("message") or "")[:200]}
        (securite if code.startswith("S") else bugs).append(constat)
    return {"ran": True, "outil": "ruff", "fichiers": len(cibles), "bugs": bugs[:CONSTATS_MAX], "securite": securite[:CONSTATS_MAX]}


def _lignes(constats: list[dict[str, Any]]) -> str:
    return "\n".join(f"- {c['fichier']}:{c['ligne']} [{c['regle']}] {c['message']}" for c in constats)


def texte(mesure: dict[str, Any] | None) -> str:
    """Ce que les revues lisent. Vide quand rien n'a été mesuré : un relecteur ne doit pas lire « aucun défaut » d'un outil
    qui n'a pas tourné."""
    if not mesure or not mesure.get("ran"):
        return ""
    bugs, securite = mesure.get("bugs") or [], mesure.get("securite") or []
    if not bugs and not securite:
        return (f"ruff, {mesure.get('fichiers')} fichier(s) Python : aucun nom indéfini, aucune redéfinition, aucun motif de "
                "faille connu (eval, exec, pickle, SQL concaténé, shell=True, secret en dur). Ne les recherche pas à la main.")
    # Banc v4b5 : « chacun est un finding » valait aussi pour les constats que la porte ne bloque pas, et le relecteur a rendu
    # CHANGES sur un S608 qu'il disait lui-même faux positif. Ceux-là, il les juge.
    def bloque(c: dict[str, Any]) -> bool:
        return c["regle"].startswith(REGLES_BLOQUANTES)

    defauts, failles = [c for c in bugs if bloque(c)], [c for c in securite if bloque(c)]
    a_juger = [c for c in (*bugs, *securite) if not bloque(c)]
    parties = ["ruff — ces constats sont exacts (fichier, ligne, règle)."]
    if defauts or failles:
        parties.append("Chacun des suivants est un finding tant qu'il n'est pas corrigé.")
    if defauts:
        parties.append("Défauts :\n" + _lignes(defauts))
    if failles:
        parties.append("Sécurité :\n" + _lignes(failles))
    if a_juger:
        parties.append("À juger, un finding seulement si une donnée externe atteint vraiment le motif (requête, secret, "
                       "condensat) ; sinon une note :\n" + _lignes(a_juger))
    return "\n".join(parties)
