"""L'atelier d'un travail : Hermes OS installe les dépendances déclarées et fait tourner les tests dans le bac à sable.

## Le défaut qu'il corrige

Essai 5 de Carnet (fact_ccb2dfe04b54, 2026-10-30) : la tâche t1 était faite, mais sa vérification échouait sur
`ImportError: email-validator`. Les tests du projet tournaient **sur l'hôte, avec l'interpréteur de Hermes OS**
(`tools/verification.py`, `{python}` = `sys.executable`) : les paquets du projet n'y étaient pas et ne pouvaient pas y
être. La réparation a tourné 94 min sur une cause qu'aucun modèle ne pouvait corriger. Deux défauts en un : un échec
d'environnement présenté comme un échec de code, et le code d'un projet exécuté hors de tout conteneur.

## Ce qu'il fait

- **Préparer** (`preparer`) : dans un conteneur jetable de la même image de base que le terminal de l'agent
  (Python 3.11), branché au seul réseau interne `hermes-os-egress` dont l'unique sortie est le proxy à liste blanche
  (`runtime/proxy_sortie.py`), Hermes OS installe ce que le projet **déclare** (`requirements*.txt`, `package.json`)
  dans `.hermes/atelier/venv` et `node_modules`. Rien n'est installé qui ne soit écrit dans un manifeste du workspace ;
  l'agent n'a qu'à déclarer. Refait seulement quand un manifeste change (empreinte).
- **Tester** (`tester`) : les tests du projet tournent dans un conteneur **sans réseau**, avec l'environnement de
  l'atelier. Plus aucun code du projet n'est exécuté sur l'hôte par la vérification d'un workspace doté d'un atelier.
- **Classer** (`classer_echec`) : un module introuvable n'est pas un défaut de code quand il est déclaré — c'est
  l'atelier ; quand il ne l'est pas, c'est une dépendance à déclarer, ce que le constructeur sait faire.

Aegis décide comme pour tout lancement de tests (`verification_run`, projet nommé) : l'atelier exécute le code du
projet, même dans un conteneur.

Le venv vit sous `.hermes/`, exclu de la comparaison avant/après des missions : ce n'est pas un livrable. Le terminal de
l'agent monte le même workspace sur `/workspace` et a le même interpréteur : il peut s'en servir tel quel.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("hermes_os.factory.atelier")

DOSSIER = ".hermes/atelier"
VENV = f"{DOSSIER}/venv"
#: La base de l'image du terminal de l'agent (`hermes-os/terminal-android:1` en dérive) : même interpréteur, au même
#: chemin (/usr/local/bin/python3.11, mesuré le 2026-10-30), donc un venv valable dans les deux conteneurs.
IMAGE = "nikolaik/python-nodejs:python3.11-nodejs20"
RESEAU = "hermes-os-egress"
PROXY = "http://hermes-os-egress-proxy:3128"
#: Les mêmes volumes de cache que le terminal filtré (`config/hooks/terminal_isole.py`, `CACHES_PAQUETS`).
CACHES = ("hermes-os-cache-pip:/root/.cache/pip", "hermes-os-cache-npm:/root/.npm")
DELAI_INSTALLATION_S = 900
DELAI_TESTS_S = 600
SORTIE_MAX = 6000
DEPENDANCES_ACCEPTATION = ".hermes/acceptation/requirements.txt"
#: Dossiers où un manifeste n'est jamais celui du projet.
_IGNORES = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


class AtelierIndisponible(RuntimeError):
    """Docker ou le proxy de sortie manque : rien n'est installé, et on le dit."""


def actif(workspace: str) -> bool:
    return (Path(workspace) / DOSSIER).is_dir()


def initialiser(workspace: str) -> None:
    dossier = Path(workspace) / DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    # Le point de restauration d'un dépôt git fait `git add -A` (`checkpoints/git_ref.py`) : sans cette ligne, le venv
    # de l'atelier (des centaines de Mo) entrerait dans les objets du dépôt à chaque point.
    ignore = dossier / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")


def _fichier_etat(workspace: str) -> Path:
    return Path(workspace) / DOSSIER / "etat.json"


def etat(workspace: str) -> dict[str, Any]:
    try:
        return json.loads(_fichier_etat(workspace).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire_etat(workspace: str, donnees: dict[str, Any]) -> None:
    f = _fichier_etat(workspace)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")


def manifestes(workspace: str) -> dict[str, list[str]]:
    """Les manifestes déclarés, chemins relatifs : à la racine et un niveau plus bas (`backend/requirements.txt`)."""
    racine = Path(workspace)
    pip: list[str] = []
    npm: list[str] = []
    candidats = [racine] + sorted(d for d in racine.iterdir() if d.is_dir() and d.name not in _IGNORES
                                  and not d.name.startswith(".")) if racine.is_dir() else []
    for d in candidats:
        for f in sorted(d.glob("requirements*.txt")):
            pip.append(f.relative_to(racine).as_posix())  # lu par le shell du conteneur : « backend\\requirements.txt » n'y existe pas
        if (d / "package.json").is_file():
            npm.append((d / "package.json").relative_to(racine).as_posix())
    # Les paquets dont les tests d'acceptation ont besoin (un `TestClient` veut `httpx`) : déclarés par TEST_DESIGNER.
    if (racine / DEPENDANCES_ACCEPTATION).is_file():
        pip.append(DEPENDANCES_ACCEPTATION)
    return {"pip": pip, "npm": npm}


def empreinte(workspace: str) -> str:
    h = hashlib.sha256()
    for eco, fichiers in sorted(manifestes(workspace).items()):
        for rel in fichiers:
            h.update(f"{eco}:{rel}\n".encode())
            try:
                h.update((Path(workspace) / rel).read_bytes())
            except OSError:
                pass
    return h.hexdigest()[:16]


#: Mémoire d'un conteneur de l'atelier ; réduite quand le modèle servi garde ses experts dans le cache de fichiers.
MEMOIRE_CONTENEUR, MEMOIRE_CONTENEUR_SOUS_CACHE = "8g", "4g"


def memoire_conteneur() -> str:
    """4 Gio quand le modèle chargé déclare `cache_gb` (Gyro), 8 sinon (décision Q17 du 2026-11-12).

    Un `npm install` ou une suite de tests de 8 Gio prend la RAM où Gyro garde ses experts : il continue de répondre, en
    relisant le SSD, de 33 à 7 tok/s. 4 Gio suffisent aux tests des missions du banc."""
    try:
        from backend.core.config import load_models_config
        from backend.runtime.llamacpp_server import get_llamacpp_server_manager

        profil = get_llamacpp_server_manager().current_profile
        entree = ((load_models_config() or {}).get("llamacpp") or {}).get(profil.tag if profil else "") or {}
    except Exception:  # noqa: BLE001 — sans réponse, la limite ordinaire
        return MEMOIRE_CONTENEUR
    return MEMOIRE_CONTENEUR_SOUS_CACHE if entree.get("cache_gb") else MEMOIRE_CONTENEUR


def _executer_conteneur(argv: list[str], delai: float) -> subprocess.CompletedProcess:
    """`docker run` nommé, et le conteneur retiré si le délai expire.

    `subprocess.run(timeout=…)` tue le client docker, pas le conteneur : le 2026-11-13, un pytest d'acceptation du travail
    annulé `fact_d622d6985061` tournait encore 4 h 19 après son délai, 8 Gio de limite réservés."""
    import uuid

    nom = f"hermes-atelier-{uuid.uuid4().hex[:12]}"
    from backend.security.conteneurs import durcir

    argv = durcir([*argv[:2], "--name", nom, *argv[2:]])
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=delai,  # noqa: S603
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        subprocess.run([argv[0], "rm", "-f", nom], capture_output=True, timeout=30, check=False)  # noqa: S603
        raise


def _docker() -> str:
    exe = shutil.which("docker")
    if exe is None:
        raise AtelierIndisponible("docker introuvable sur cette machine")
    return exe


def _monter(workspace: str) -> list[str]:
    return ["-v", f"{Path(workspace).resolve()}:/workspace", "-w", "/workspace"]


def _autoriser(workspace: str, projet_id: Optional[str], quoi: str, aegis: Any = None) -> Optional[str]:
    """La décision d'Aegis, comme pour tout lancement de tests. Rend la raison d'un refus, sinon None."""
    try:
        from backend.security.aegis_engine import ActionRequest, Verdict

        if aegis is None:
            from backend.core.agent_registry import get_agent_registry

            aegis = get_agent_registry().get("aegis")
        decision = aegis.evaluate(ActionRequest(
            action_type="verification_run", description=f"Atelier de la Factory : {quoi} dans {workspace}",
            target_path=workspace, requesting_agent="veritas", project_id=projet_id))
        return None if decision.verdict is Verdict.ALLOW else f"Aegis : {decision.verdict.value} — {decision.reason}"
    except Exception as exc:  # noqa: BLE001 — sans décision, on n'exécute rien
        return f"décision Aegis impossible : {type(exc).__name__}: {exc}"


def _script_installation(m: dict[str, list[str]]) -> str:
    lignes = ["set -e"]
    if m["pip"]:
        lignes.append(f"[ -x {VENV}/bin/python ] || python -m venv {VENV}")
        exigences = " ".join(f"-r '{f}'" for f in m["pip"])
        # pytest toujours : c'est le contrôle de la recette, et un projet qui ne le déclare pas se teste quand même.
        lignes.append(f"{VENV}/bin/pip install --disable-pip-version-check -q pytest {exigences}")
    for pj in m["npm"]:
        dossier = str(Path(pj).parent) or "."
        lignes.append(f"(cd '{dossier}' && npm install --no-audit --no-fund --loglevel=error)")
    return "\n".join(lignes)


def preparer(workspace: str, projet_id: Optional[str] = None, *, aegis: Any = None,
             forcer: bool = False) -> dict[str, Any]:
    """Installer ce que le projet déclare. Idempotent : rien n'est refait tant que les manifestes n'ont pas changé.

    Rend l'état écrit dans `.hermes/atelier/etat.json` : `statut` = `pret` | `echec` | `rien_a_installer` | `inactif`,
    et `cause` sur un échec (`proxy_indisponible`, `aegis`, `installation`, `delai`, `docker`)."""
    if not actif(workspace):
        return {"statut": "inactif"}
    m = manifestes(workspace)
    emp = empreinte(workspace)
    avant = etat(workspace)
    if not forcer and avant.get("empreinte") == emp and avant.get("statut") in ("pret", "rien_a_installer"):
        return avant
    base = {"empreinte": emp, "manifestes": m, "quand": time.time()}
    if not m["pip"] and not m["npm"]:
        # Rien de déclaré : un venv avec pytest quand même, pour que les tests d'un projet Python sans manifeste
        # tournent dans l'atelier (un dossier neuf écrit `test_x.py` avant tout requirements.txt).
        m = {"pip": [], "npm": []}
    try:
        exe = _docker()
        from backend.runtime import proxy_sortie

        if not proxy_sortie.pret():
            proxy_sortie.assurer()
        if not proxy_sortie.pret():
            res = {**base, "statut": "echec", "cause": "proxy_indisponible",
                   "sortie": "le proxy de sortie ne tourne pas : rien n'a pu être téléchargé"}
            _ecrire_etat(workspace, res)
            return res
    except AtelierIndisponible as exc:
        res = {**base, "statut": "echec", "cause": "docker", "sortie": str(exc)}
        _ecrire_etat(workspace, res)
        return res
    refus = _autoriser(workspace, projet_id, "installation des dépendances déclarées", aegis)
    if refus:
        res = {**base, "statut": "echec", "cause": "aegis", "sortie": refus}
        _ecrire_etat(workspace, res)
        return res
    script = _script_installation(m) if (m["pip"] or m["npm"]) else \
        f"set -e\n[ -x {VENV}/bin/python ] || python -m venv {VENV}\n{VENV}/bin/pip install --disable-pip-version-check -q pytest"
    argv = [exe, "run", "--rm", "--network", RESEAU,
            "-e", f"HTTP_PROXY={PROXY}", "-e", f"HTTPS_PROXY={PROXY}",
            "-e", f"http_proxy={PROXY}", "-e", f"https_proxy={PROXY}",
            "-e", "NO_PROXY=localhost,127.0.0.1", "--cpus", "4", "--memory", memoire_conteneur(),
            *[a for c in CACHES for a in ("-v", c)], *_monter(workspace), IMAGE, "sh", "-c", script]
    debut = time.monotonic()
    try:
        p = _executer_conteneur(argv, DELAI_INSTALLATION_S)
    except subprocess.TimeoutExpired:
        res = {**base, "statut": "echec", "cause": "delai",
               "sortie": f"installation interrompue après {DELAI_INSTALLATION_S} s"}
        _ecrire_etat(workspace, res)
        return res
    sortie = ((p.stdout or "") + (p.stderr or ""))[-SORTIE_MAX:]
    res = {**base, "duree_s": round(time.monotonic() - debut, 1), "sortie": sortie,
           "statut": "pret" if p.returncode == 0 else "echec",
           **({} if p.returncode == 0 else {"cause": "installation"})}
    if not (m["pip"] or m["npm"]) and p.returncode == 0:
        res["statut"] = "rien_a_installer"
    _ecrire_etat(workspace, res)
    logger.info("atelier %s : %s en %.1f s", workspace, res["statut"], res["duree_s"])
    return res


#: Les commandes de test par runner, dans le conteneur. Même liste fermée que `config/verification.yaml`.
_TESTS = {
    "pytest": [f"{VENV}/bin/python", "-m", "pytest", "-q"],
    "npm_test": ["npm", "test", "--silent"],
}


def tester(workspace: str, runner: str, projet_id: Optional[str] = None, *, aegis: Any = None) -> dict[str, Any]:
    """Les tests du projet dans un conteneur sans réseau, avec l'environnement de l'atelier (préparé au besoin).

    Même forme que `mission.verification._verdict_des_tests` : `ran`, `runner`, `passed`, `exit_code`, `reason`,
    `output` ; et `environnement` quand l'atelier n'a pas pu être préparé (la cause n'est pas le code)."""
    if runner not in _TESTS:
        return {"ran": False, "runner": runner, "reason": f"runner {runner} hors de l'atelier"}
    prep = preparer(workspace, projet_id, aegis=aegis)
    if prep.get("statut") == "echec":
        return {"ran": False, "runner": runner, "environnement": True,
                "reason": f"atelier non préparé ({prep.get('cause')}) : {str(prep.get('sortie', ''))[-500:]}"}
    refus = _autoriser(workspace, projet_id, f"tests ({runner})", aegis)
    if refus:
        return {"ran": False, "runner": runner, "reason": refus}
    try:
        exe = _docker()
    except AtelierIndisponible as exc:
        return {"ran": False, "runner": runner, "environnement": True, "reason": str(exc)}
    argv = [exe, "run", "--rm", "--network", "none", "--cpus", "4", "--memory", memoire_conteneur(),
            *_monter(workspace), IMAGE, *_TESTS[runner]]
    try:
        p = _executer_conteneur(argv, DELAI_TESTS_S)
    except subprocess.TimeoutExpired:
        return {"ran": False, "runner": runner, "reason": f"tests interrompus après {DELAI_TESTS_S} s"}
    sortie = ((p.stdout or "") + (p.stderr or ""))
    # pytest code 5 : aucun test collecté — rien de mesuré, pas un échec. Quel que soit le lanceur : banc des constructeurs
    # (2026-10-30), t1 « initialiser les dépendances » avait créé un `package.json` dont le script `test` lance pytest ;
    # `npm test` rendait le code 5 de pytest et la vérification l'a lu comme un échec — deux échecs, travail bloqué.
    if p.returncode == 5 and (runner == "pytest" or re.search(r"no tests ran|collected 0 items", sortie, re.I)):
        return {"ran": False, "runner": runner, "reason": "aucun test collecté", "output": sortie[-2000:]}
    return {"ran": True, "runner": runner, "passed": p.returncode == 0, "exit_code": p.returncode,
            "reason": "", "output": sortie[-2000:], "atelier": True}


def tester_acceptation(workspace: str, noms: list[str], projet_id: Optional[str] = None, *, aegis: Any = None) -> dict[str, Any]:
    """Les tests d'acceptation nommés (`factory/acceptation.py`), dans le même conteneur sans réseau que `tester`.

    Lancés depuis la racine du projet : `python -m pytest` y met le paquet du projet sur `sys.path`. La configuration de
    pytest du projet n'entre pas en jeu : un `addopts` posé par le constructeur ne décide pas de ce qui est joué. Ses
    `conftest.py` non plus (`--confcutdir`) ; seul celui des tests d'acceptation, posé et protégé par Hermes OS, est chargé."""
    from backend.factory import acceptation

    prep = preparer(workspace, projet_id, aegis=aegis)
    if prep.get("statut") == "echec":
        return {"ran": False, "environnement": True,
                "reason": f"atelier non préparé ({prep.get('cause')}) : {str(prep.get('sortie', ''))[-500:]}"}
    refus = _autoriser(workspace, projet_id, "tests d'acceptation", aegis)
    if refus:
        return {"ran": False, "reason": refus}
    try:
        exe = _docker()
    except AtelierIndisponible as exc:
        return {"ran": False, "environnement": True, "reason": str(exc)}
    chemins = [f"{acceptation.DOSSIER}/{n}" for n in noms]
    py = [c for c in chemins if c.endswith(".py")]
    js = [c for c in chemins if not c.endswith(".py")]
    sortie, code = "", 0
    for commande in ([*[f"{VENV}/bin/python", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", "-c", "/dev/null",
                        "--rootdir=/workspace", "--import-mode=importlib",
                        f"--confcutdir=/workspace/{acceptation.DOSSIER}"], *py] if py else None,
                     ["node", "--test", *js] if js else None):
        if commande is None:
            continue
        argv = [exe, "run", "--rm", "--network", "none", "--cpus", "4", "--memory", memoire_conteneur(), "-e", "PYTHONPATH=/workspace",
                "-e", "PYTHONDONTWRITEBYTECODE=1", *_monter(workspace), IMAGE, *commande]
        try:
            p = _executer_conteneur(argv, DELAI_TESTS_S)
        except subprocess.TimeoutExpired:
            return {"ran": True, "passed": False, "exit_code": 124, "verts": 0, "rouges": len(noms),
                    "output": f"tests d'acceptation interrompus après {DELAI_TESTS_S} s : boucle ou attente sans fin ?"}
        sortie += (p.stdout or "") + (p.stderr or "")
        code = code or p.returncode
    verts, rouges = acceptation.compter(sortie)
    return {"ran": True, "passed": code == 0 and verts > 0, "exit_code": code, "verts": verts,
            "rouges": rouges or (0 if code == 0 else 1), "output": sortie[-6000:], "atelier": True, "fichiers": noms}


_MODULE_ABSENT = re.compile(r"(?:ModuleNotFoundError: No module named|ImportError: No module named) ['\"]([\w.]+)['\"]")
_IMPORT_ECHOUE = re.compile(r"ImportError: ([\w.-]+) is not installed|ImportError: .*?install ([\w.-]+)", re.I)
_PORT_PRIS = re.compile(r"Address already in use|EADDRINUSE", re.I)


def _normaliser(nom: str) -> str:
    return re.sub(r"[-_.]+", "-", nom.strip().lower())


def _declares(workspace: str) -> set[str]:
    noms: set[str] = set()
    for rel in manifestes(workspace)["pip"]:
        try:
            lignes = (Path(workspace) / rel).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ligne in lignes:
            ligne = ligne.split("#", 1)[0].strip()
            if not ligne or ligne.startswith("-"):
                continue
            base = re.split(r"[<>=!~;\s]", ligne, 1)[0]
            nom, _, extras = base.partition("[")
            noms.add(_normaliser(nom))
            for e in extras.rstrip("]").split(","):
                if e.strip():
                    # `pydantic[email]` apporte email-validator : l'extra se déclare sous son nom usuel.
                    noms.add(_normaliser(e) + "-validator" if e.strip() == "email" else _normaliser(e))
    return noms


def _local(workspace: str, module: str) -> bool:
    tete = module.split(".")[0]
    racine = Path(workspace)
    for base in (racine, *(d for d in racine.iterdir() if d.is_dir() and d.name not in _IGNORES)):
        if (base / tete).is_dir() or (base / f"{tete}.py").is_file():
            return True
    return False


def classer_echec(sortie: str, workspace: str) -> tuple[str, str]:
    """La nature d'un échec de tests : `environnement` (l'atelier, pas le code), `dependance_non_declaree` (le
    constructeur doit l'ajouter au manifeste), ou `code`. Rend `(classe, explication)`."""
    texte = sortie or ""
    if _PORT_PRIS.search(texte):
        return "environnement", "un port est déjà pris dans le conteneur de test"
    m = _MODULE_ABSENT.search(texte)
    nom = (m.group(1) if m else "") or ""
    if not nom:
        m2 = _IMPORT_ECHOUE.search(texte)
        nom = (m2.group(1) or m2.group(2)) if m2 else ""
    if not nom:
        return "code", ""
    if _local(workspace, nom):
        return "code", f"le module local « {nom} » est introuvable à l'import : chemin ou nom de paquet faux"
    declares = _declares(workspace)
    variantes = {_normaliser(nom), _normaliser(nom.split(".")[0])}
    if variantes & declares:
        return "environnement", f"« {nom} » est déclaré mais absent de l'atelier"
    return "dependance_non_declaree", (
        f"le module « {nom} » est importé mais n'est déclaré dans aucun requirements*.txt : ajoute le paquet qui le "
        "fournit au manifeste (Hermes OS l'installe dans l'atelier), ne l'installe pas toi-même hors de l'atelier")


# ── Audit des dépendances déclarées (B3, 2026-11-14) ────────────────────────────────────────────────────────────────

DELAI_AUDIT_S = 300
#: npm classe ses avis (low → critical) ; seul `critical` bloque (décision B3 de l'opérateur, « faille critique »).
SEVERITES_BLOQUANTES = ("critical",)
_MARQUE = "@@hermes-audit"


#: Ce qui nomme une configuration d'eslint, plate (v9) ou ancienne.
_CONFIGS_ESLINT = ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts", ".eslintrc",
                   ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml")
_TSC = re.compile(r"^(.+?)\((\d+),\d+\): error (TS\d+): (.*)$")


def _script_typage(workspace: str, dossier: str) -> list[str]:
    """`tsc --noEmit` et eslint (erreurs seules) d'un projet npm, avec **ses** binaires : B3 du 2026-11-12. Sans
    `node_modules`, rien : des dépendances jamais installées feraient un « Cannot find module » par import, un faux
    défaut. eslint n'est lancé qu'avec une configuration du projet ; jamais `--fix`, le conteneur ne réécrit rien."""
    d = Path(workspace) / dossier
    bin_ = d / "node_modules" / ".bin"
    lignes = []
    if (d / "tsconfig.json").is_file():
        if (bin_ / "tsc").exists():
            lignes.append(f"echo '{_MARQUE} tsc {dossier}'; (cd '{dossier}' && ./node_modules/.bin/tsc --noEmit "
                          "--pretty false 2>&1 || true)")
        else:
            lignes.append(f"echo '{_MARQUE} tsc-absent {dossier}'")
    if (bin_ / "eslint").exists() and any((d / c).is_file() for c in _CONFIGS_ESLINT):
        lignes.append(f"echo '{_MARQUE} eslint {dossier}'; (cd '{dossier}' && ./node_modules/.bin/eslint . --quiet "
                      "-f json 2>/dev/null || true)")
    return lignes


def _script_audit(m: dict[str, list[str]], workspace: str = "") -> str:
    lignes = []
    for pj in m["npm"]:
        dossier = str(Path(pj).parent) or "."
        # `npm audit` exige un verrou (« requires an existing lockfile ») : calculé dans une copie, depuis le registre, sans
        # rien installer ni exécuter ; le projet livré n'en reçoit pas un qu'il n'avait pas.
        lignes.append(f"echo '{_MARQUE} npm {dossier}'; (t=$(mktemp -d) && cp '{dossier}'/package.json "
                      f"'{dossier}'/package-lock.json \"$t\" 2>/dev/null; cd \"$t\" && {{ [ -f package-lock.json ] || "
                      "npm install --package-lock-only --ignore-scripts --no-audit --no-fund --loglevel=error "
                      ">/dev/null 2>&1; } && npm audit --json --loglevel=error 2>/dev/null || true)")
        if workspace:
            lignes.extend(_script_typage(workspace, dossier))
    if m["pip"]:
        lignes.append(f"[ -x {VENV}/bin/python ] || python -m venv {VENV}")
        lignes.append(f"{VENV}/bin/pip install --disable-pip-version-check -q pip-audit >/dev/null 2>&1 || true")
        for f in m["pip"]:
            lignes.append(f"echo '{_MARQUE} pip {f}'; {VENV}/bin/pip-audit -r '{f}' --format json --progress-spinner off "
                          "2>/dev/null || true")
    return "\n".join(lignes)


def lire_audit(sortie: str) -> dict[str, list[dict[str, Any]]]:
    """Les avis de `npm audit --json` et `pip-audit --format json`, découpés par les marques du script. Pure."""
    npm: list[dict[str, Any]] = []
    pip: list[dict[str, Any]] = []
    tsc: list[dict[str, Any]] = []
    eslint: list[dict[str, Any]] = []
    non_mesure: list[str] = []
    for bloc in sortie.split(_MARQUE)[1:]:
        entete, _, corps = bloc.partition("\n")
        outil, _, source = entete.strip().partition(" ")
        prefixe = "" if source in ("", ".") else source.rstrip("/") + "/"
        if outil == "tsc-absent":
            non_mesure.append(f"{source} : tsconfig.json sans node_modules, tsc non lancé")
            continue
        if outil == "tsc":
            for ligne in corps.splitlines():
                m = _TSC.match(ligne.strip())
                if m:
                    tsc.append({"fichier": prefixe + m.group(1), "ligne": int(m.group(2)), "regle": f"tsc-{m.group(3)}",
                                "message": m.group(4)[:200]})
            continue
        debut = corps.find("{")
        try:
            donnees = json.loads(corps[debut:corps.rfind("}") + 1]) if debut >= 0 and outil != "eslint" else {}
        except ValueError:
            continue
        if outil == "eslint":
            try:
                fichiers = json.loads(corps[corps.find("["):corps.rfind("]") + 1]) if "[" in corps else []
            except ValueError:
                fichiers = []
            for f in fichiers if isinstance(fichiers, list) else []:
                chemin = str(f.get("filePath") or "").removeprefix("/workspace/")
                for msg in f.get("messages") or []:
                    if msg.get("severity") == 2:
                        eslint.append({"fichier": chemin, "ligne": int(msg.get("line") or 0),
                                       "regle": f"eslint-{msg.get('ruleId') or 'syntaxe'}",
                                       "message": str(msg.get("message") or "")[:200]})
            continue
        if outil == "npm":
            for nom, v in (donnees.get("vulnerabilities") or {}).items():
                titres = [x.get("title", "") for x in v.get("via") or [] if isinstance(x, dict)]
                npm.append({"source": source, "paquet": nom, "severite": v.get("severity", ""),
                            "titre": (titres[0] if titres else "")[:160], "correctif": bool(v.get("fixAvailable"))})
        elif outil == "pip":
            for d in donnees.get("dependencies") or []:
                for v in d.get("vulns") or []:
                    pip.append({"source": source, "paquet": d.get("name", ""), "version": d.get("version", ""),
                                "avis": v.get("id", ""), "correctif": ", ".join(v.get("fix_versions") or [])})
    # pip-audit répète un avis quand plusieurs alias le désignent : une ligne par paquet et par avis.
    pip = list({(x["source"], x["paquet"], x["avis"]): x for x in pip}.values())
    return {"npm": npm, "pip": pip, "tsc": tsc, "eslint": eslint, "non_mesure": non_mesure}


def auditer(workspace: str, projet_id: Optional[str] = None, *, aegis: Any = None) -> dict[str, Any]:
    """`{"ran", "npm": [...], "pip": [...]}` pour les manifestes déclarés, par le proxy filtré (registres npm et PyPI).
    `ran` faux : rien n'a été audité, et l'absence d'avis ne vaut alors rien."""
    if not actif(workspace):
        return {"ran": False, "raison": "atelier inactif"}
    m = manifestes(workspace)
    if not m["pip"] and not m["npm"]:
        return {"ran": False, "raison": "aucun manifeste déclaré"}
    try:
        exe = _docker()
        from backend.runtime import proxy_sortie

        if not proxy_sortie.pret():
            proxy_sortie.assurer()
        if not proxy_sortie.pret():
            return {"ran": False, "raison": "proxy de sortie indisponible"}
    except AtelierIndisponible as exc:
        return {"ran": False, "raison": str(exc)}
    refus = _autoriser(workspace, projet_id, "audit des dépendances déclarées", aegis)
    if refus:
        return {"ran": False, "raison": refus}
    argv = [exe, "run", "--rm", "--network", RESEAU,
            "-e", f"HTTP_PROXY={PROXY}", "-e", f"HTTPS_PROXY={PROXY}",
            "-e", f"http_proxy={PROXY}", "-e", f"https_proxy={PROXY}",
            "-e", "NO_PROXY=localhost,127.0.0.1", "--cpus", "2", "--memory", memoire_conteneur(),
            *[a for c in CACHES for a in ("-v", c)], *_monter(workspace), IMAGE, "sh", "-c", _script_audit(m, workspace)]
    try:
        p = _executer_conteneur(argv, DELAI_AUDIT_S)
    except subprocess.TimeoutExpired:
        return {"ran": False, "raison": f"audit interrompu après {DELAI_AUDIT_S} s"}
    return {"ran": True, **lire_audit(p.stdout or "")}
