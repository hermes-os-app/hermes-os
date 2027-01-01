"""Préparer un benchmark : environnement isolé, dépôt, données — un geste
explicite, jamais au démarrage ni au lancement d'une campagne.

Chaque benchmark externe a son virtualenv sous `<état>/qualif/envs/<nom>`,
créé par `uv` avec la version de Python que déclare le catalogue. Jamais
le `.venv` de Hermes OS (HOS-103 : un `hermes update` y a cassé huit
modules de test en resynchronisant des dépendances étrangères), jamais
celui de Hermes Agent.

Épinglage : la première préparation résout les versions et les écrit dans
`MANIFESTE.json` (paquets gelés, commit du dépôt, révision et sha256 de
chaque fichier de données). Les préparations suivantes **réinstallent ces
versions-là** — un benchmark ne change pas sous les pieds d'une campagne
parce qu'un amont a publié. `rafraichir=True` est le seul moyen de
re-résoudre, et il le dit dans le manifeste.

Les licences ambiguës ne bloquent pas la préparation (lire une licence
n'oblige à rien) mais bloquent l'exécution — voir disponibilite.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.definitions import Benchmark

logger = logging.getLogger("hermes_os.benchmark_suite.qualif.preparation")

UV = Path.home() / ".local/share/hermes-os/uv-venv/bin/uv"
#: Les téléchargements de données passent par un environnement outil
#: unique : `huggingface_hub` n'a rien à faire dans l'environnement d'un
#: scorer.
ENV_DONNEES = "outils_donnees"
#: Au-delà, l'intégrité se contrôle sur la taille, pas le sha256 complet,
#: à chaque exécution (le sha256 reste dans le manifeste).
SEUIL_SHA_COMPLET = 512 * 1024 * 1024

Journal = Callable[[str], None]


class PreparationEchouee(RuntimeError):
    pass


def python_env(nom: str) -> Path:
    return local.dossier_env(nom) / "bin" / "python"


def manifeste_env(nom: str) -> Optional[dict[str, Any]]:
    f = local.dossier_env(nom) / "MANIFESTE.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def dossier_depot(bench: Benchmark) -> Path:
    return local.dossier_env(bench.preparation.get("environnement") or bench.id) / "depot"


def manifeste_donnees(bench_id: str) -> Optional[dict[str, Any]]:
    f = local.dossier_donnees(bench_id) / "MANIFESTE.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def jeux_declares(bench: Benchmark) -> list[dict[str, str]]:
    """`[{"hf_dataset": id, "revision": sha|None, "fichiers": motif|None}]`."""
    sortie = []
    for d in bench.preparation.get("donnees") or []:
        if isinstance(d, dict) and d.get("hf_dataset"):
            sortie.append({"hf_dataset": str(d["hf_dataset"]),
                           "revision": d.get("revision"), "fichiers": d.get("fichiers")})
    return sortie


def etat(bench: Benchmark, *, empreintes: bool = False) -> dict[str, Any]:
    """Ce qui est prêt, sans rien toucher. `empreintes` : recalculer les
    sha256 (lent sur des centaines de Mo) ; sinon tailles seulement."""
    prep = bench.preparation or {}
    env = prep.get("environnement")
    sortie: dict[str, Any] = {"benchmark": bench.id, "besoin_preparation": bool(prep)}
    if env and (prep.get("paquets") or prep.get("depot") or prep.get("python")):
        m = manifeste_env(env)
        sortie["environnement"] = {"nom": env, "pret": bool(m) and python_env(env).is_file(),
                                   "manifeste": m}
    if prep.get("depot"):
        d = dossier_depot(bench)
        sortie["depot"] = {"pret": (d / ".git").is_dir(), "chemin": str(d)}
    if jeux_declares(bench):
        m = manifeste_donnees(bench.id)
        sortie["donnees"] = {"pret": bool(m) and verifier_donnees(bench.id, m, empreintes=empreintes) is None,
                             "manifeste": m}
    sortie["docker_requis"] = bool(prep.get("docker"))
    sortie["pret"] = all(v.get("pret", True) for k, v in sortie.items()
                         if isinstance(v, dict) and k in ("environnement", "depot", "donnees"))
    return sortie


def verifier_donnees(bench_id: str, manifeste: dict[str, Any], *,
                     empreintes: bool = True) -> Optional[str]:
    """None si les fichiers du manifeste sont là et intègres, sinon la raison."""
    racine = local.dossier_donnees(bench_id)
    total = sum(int(f.get("taille") or 0) for f in manifeste.get("fichiers") or [])
    for f in manifeste.get("fichiers") or []:
        p = racine / f["chemin"]
        if not p.is_file():
            return f"fichier manquant : {f['chemin']}"
        if p.stat().st_size != int(f["taille"]):
            return f"taille inattendue : {f['chemin']}"
        if empreintes and total <= SEUIL_SHA_COMPLET and _sha256(p) != f["sha256"]:
            return f"empreinte inattendue : {f['chemin']}"
    return None


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


async def _executer(args: list[str], *, cwd: Optional[Path] = None, delai: float = 1800,
                    journal: Journal, env: Optional[dict[str, str]] = None) -> str:
    journal("$ " + " ".join(args))
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd) if cwd else None, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, env=env)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), delai)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise PreparationEchouee(f"délai dépassé : {' '.join(args[:3])}")
    texte = out.decode(errors="replace")
    if proc.returncode != 0:
        raise PreparationEchouee(f"échec ({proc.returncode}) : {' '.join(args[:4])}\n{texte[-1500:]}")
    return texte


def _env_sans_secrets() -> dict[str, str]:
    """L'environnement des sous-processus de préparation : aucun jeton
    d'API ne doit finir dans un journal de préparation ni dans un
    environnement de benchmark."""
    garder = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "XDG_CACHE_HOME", "UV_CACHE_DIR")
    return {k: v for k, v in os.environ.items() if k in garder}


async def preparer_env(nom: str, python: str, paquets: list[str], *, journal: Journal,
                       rafraichir: bool = False, depot: Optional[Path] = None,
                       depot_sans_dependances: bool = False) -> dict[str, Any]:
    if not UV.is_file():
        raise PreparationEchouee(f"uv introuvable ({UV})")
    dossier = local.dossier_env(nom)
    ancien = None if rafraichir else manifeste_env(nom)
    env = _env_sans_secrets()
    if not python_env(nom).is_file():
        dossier.mkdir(parents=True, exist_ok=True)
        await _executer([str(UV), "venv", "--allow-existing", "--python", python, str(dossier)], journal=journal, env=env)
    gel = (ancien or {}).get("paquets_geles")
    if gel:
        # Réinstaller exactement les versions de la première préparation.
        contraintes = dossier / "contraintes.txt"
        contraintes.write_text("\n".join(gel) + "\n", encoding="utf-8")
        await _executer([str(UV), "pip", "install", "--python", str(python_env(nom)),
                         "-r", str(contraintes)], journal=journal, env=env)
    elif paquets:
        await _executer([str(UV), "pip", "install", "--python", str(python_env(nom)), *paquets],
                        journal=journal, env=env)
    if depot is not None and (depot / "pyproject.toml").is_file():
        # Première fois : avec ses dépendances (gelées ensuite) ; après,
        # sans — les contraintes ci-dessus les ont déjà posées à l'identique.
        await _executer([str(UV), "pip", "install", "--python", str(python_env(nom)),
                         *(["--no-deps"] if (gel or depot_sans_dependances) else []),
                         "-e", str(depot)],
                        journal=journal, env=env)
    fige = await _executer([str(UV), "pip", "freeze", "--python", str(python_env(nom))],
                           journal=lambda _m: None, env=env)
    manifeste = {"nom": nom, "python": python, "paquets_demandes": paquets,
                 "paquets_geles": [l for l in fige.splitlines()
                                   if ("==" in l or " @ " in l) and not l.startswith("-e ")],
                 "prepare_le": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "rafraichi": rafraichir or None,
                 "premiere_preparation": (ancien or {}).get("premiere_preparation")
                 or time.strftime("%Y-%m-%dT%H:%M:%S")}
    (dossier / "MANIFESTE.json").write_text(json.dumps(manifeste, indent=2, ensure_ascii=False),
                                            encoding="utf-8")
    return manifeste


async def preparer_depot(bench: Benchmark, *, journal: Journal, rafraichir: bool = False) -> dict[str, Any]:
    url = str(bench.preparation["depot"])
    d = dossier_depot(bench)
    m = manifeste_env(bench.preparation.get("environnement") or bench.id) or {}
    commit = bench.preparation.get("commit") or (
        None if rafraichir else (m.get("depot") or {}).get("commit"))
    if not (d / ".git").is_dir():
        d.parent.mkdir(parents=True, exist_ok=True)
        await _executer(["git", "clone", "--filter=blob:none", url, str(d)], journal=journal,
                        env=_env_sans_secrets())
    if commit:
        await _executer(["git", "-C", str(d), "checkout", "--detach", commit], journal=journal,
                        env=_env_sans_secrets())
    tete = (await _executer(["git", "-C", str(d), "rev-parse", "HEAD"], journal=lambda _m: None,
                            env=_env_sans_secrets())).strip()
    return {"url": url, "commit": tete}


_SCRIPT_HF = r"""
import json, sys
from huggingface_hub import HfApi, snapshot_download
spec = json.loads(sys.argv[1])
api = HfApi()
rev = spec.get("revision") or api.dataset_info(spec["hf_dataset"]).sha
chemin = snapshot_download(repo_id=spec["hf_dataset"], repo_type="dataset", revision=rev,
                           local_dir=spec["dossier"], allow_patterns=spec.get("fichiers"))
print(json.dumps({"revision": rev, "chemin": chemin}))
"""


async def preparer_donnees(bench: Benchmark, *, journal: Journal, rafraichir: bool = False) -> dict[str, Any]:
    ancien = None if rafraichir else manifeste_donnees(bench.id)
    revisions = {j["hf_dataset"]: j["revision"] for j in (ancien or {}).get("jeux") or []}
    if not python_env(ENV_DONNEES).is_file() or not manifeste_env(ENV_DONNEES):
        await preparer_env(ENV_DONNEES, "3.12", ["huggingface_hub"], journal=journal)
    racine = local.dossier_donnees(bench.id)
    racine.mkdir(parents=True, exist_ok=True)
    jeux = []
    for j in jeux_declares(bench):
        nom = j["hf_dataset"].replace("/", "__")
        spec = {"hf_dataset": j["hf_dataset"], "dossier": str(racine / nom),
                "revision": j["revision"] or revisions.get(j["hf_dataset"]),
                "fichiers": j["fichiers"]}
        env = _env_sans_secrets() | {"HF_HUB_DISABLE_TELEMETRY": "1"}
        sortie = await _executer([str(python_env(ENV_DONNEES)), "-c", _SCRIPT_HF, json.dumps(spec)],
                                 journal=journal, env=env, delai=7200)
        info = json.loads(sortie.strip().splitlines()[-1])
        jeux.append({"hf_dataset": j["hf_dataset"], "revision": info["revision"], "dossier": nom})
    fichiers = []
    for p in sorted(racine.rglob("*")):
        if p.is_file() and p.name != "MANIFESTE.json" and ".cache" not in p.parts:
            fichiers.append({"chemin": str(p.relative_to(racine)), "taille": p.stat().st_size,
                             "sha256": _sha256(p)})
    manifeste = {"benchmark": bench.id, "jeux": jeux, "fichiers": fichiers,
                 "prepare_le": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (racine / "MANIFESTE.json").write_text(json.dumps(manifeste, indent=2, ensure_ascii=False),
                                           encoding="utf-8")
    return manifeste


async def preparer(bench: Benchmark, *, journal: Optional[Journal] = None,
                   rafraichir: bool = False) -> dict[str, Any]:
    """Prépare tout ce que déclare `bench.preparation`. Idempotent ; ne
    lance aucun modèle."""
    journal = journal or (lambda m: logger.info("[qualif:%s] %s", bench.id, m))
    prep = bench.preparation or {}
    rapport: dict[str, Any] = {"benchmark": bench.id}
    if prep.get("docker") and shutil.which("docker") is None:
        raise PreparationEchouee("Docker requis et introuvable")
    depot = None
    if prep.get("depot"):
        rapport["depot"] = await preparer_depot(bench, journal=journal, rafraichir=rafraichir)
        depot = dossier_depot(bench)
    env = prep.get("environnement")
    if env and (prep.get("paquets") or prep.get("python") or depot):
        m = await preparer_env(env, str(prep.get("python") or "3.12"), list(prep.get("paquets") or []),
                               journal=journal, rafraichir=rafraichir, depot=depot,
                               depot_sans_dependances=bool(prep.get("depot_sans_dependances")))
        if "depot" in rapport:
            m["depot"] = rapport["depot"]
            (local.dossier_env(env) / "MANIFESTE.json").write_text(
                json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
        rapport["environnement"] = {"nom": env, "paquets": len(m["paquets_geles"])}
    if prep.get("nltk") and env:
        # Les vérificateurs téléchargent ces ressources à l'import s'ils ne
        # les trouvent pas : on les pose ici pour que la notation tourne
        # hors ligne.
        cible = local.dossier_env(env) / "nltk_data"
        await _executer([str(python_env(env)), "-c",
                         "import sys, nltk\nfor r in sys.argv[2:]: assert nltk.download(r, download_dir=sys.argv[1], quiet=True), r",
                         str(cible), *prep["nltk"]], journal=journal, env=_env_sans_secrets())
        rapport["nltk"] = list(prep["nltk"])
    if jeux_declares(bench):
        m = await preparer_donnees(bench, journal=journal, rafraichir=rafraichir)
        rapport["donnees"] = {"jeux": m["jeux"], "fichiers": len(m["fichiers"])}
    return rapport
