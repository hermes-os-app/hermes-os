"""Ce qui est installé, ce qui est publié — pour chaque composant mis à jour
depuis le Cockpit (2026-10-16).

Trois composants, trois canaux, et chacun suit ce qu'il **publie**, jamais
une branche de développement :

* **Hermes OS** — son dépôt git, `origin/main`, en avance rapide seulement
  (le canal de `scripts/maj_git.py`).
* **Hermes Agent** — ses **releases** (`vX.Y.Z`). `hermes update` ne sait
  suivre que `main` : le 2026-10-16, il annonçait 13 611 commits de retard
  sur une installation en v0.21.5, qui était pourtant la dernière release.
  Suivre `main`, c'est faire tourner un agent qu'aucune release n'a validé.
* **llama.cpp** — ses releases stables GitHub (`vX.Y.Z`), recompilées avec
  `GGML_CUDA_FA_ALL_QUANTS` : le paquet système en est privé, et l'attention
  d'une paire KV mixte retombe alors sur le CPU sans une ligne d'erreur.

* **Strata** (2026-12-11) — ses tags `vX.Y.Z` (Niko1221/Strata), recompilés
  pour la RX 6800 avec le ROCm du système : `backend/maj/strata.py`.

* **Graphify** et **Obsidian** (2026-12-31) : `backend/maj/graphify.py`.

**Un seul PC voit tout cela, celui de l'auteur** (2026-12-31). Une version neuve de l'agent ou de Strata peut casser Hermes OS :
l'auteur l'essaie, puis publie. Partout ailleurs, une seule annonce, la version publiée de Hermes OS et ce qu'elle apporte.

Une vérification ne modifie rien : `git fetch`, une requête HTTP, la
lecture d'un `--version`. Une version qu'on ne sait pas lire est
« inconnue », jamais supposée à jour.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger("hermes_os.maj.composants")

INSTALLATION = Path(__file__).resolve().parents[2]

HERMES_OS = "hermes_os"
HERMES_AGENT = "hermes_agent"
LLAMACPP = "llamacpp"
STRATA = "strata"
GRAPHIFY = "graphify"
OBSIDIAN = "obsidian"

#: L'ordre d'application : Hermes OS en dernier, parce que sa mise à jour
#: redémarre le backend qui pilote les deux autres.
ORDRE = (HERMES_AGENT, LLAMACPP, STRATA, GRAPHIFY, HERMES_OS)

NOMS = {HERMES_OS: "Hermes OS", HERMES_AGENT: "Hermes Agent", LLAMACPP: "llama.cpp", STRATA: "Strata", GRAPHIFY: "Graphify",
        OBSIDIAN: "Obsidian"}

#: L'étiquette git d'une version publiée, comme `publication.prochaine` la numérote.
ETIQUETTE = re.compile(r"^version-(\d{4}\.\d{1,2}\.\d{1,2}\.\d+)$")

RELEASES_LLAMACPP = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"

#: Ce qu'il faut pour recompiler llama.cpp (packaging/omarchy/build-llama-fa.sh).
OUTILS_COMPILATION = ("git", "cmake", "/opt/rocm/bin/amdclang++")


@dataclass
class EtatComposant:
    id: str
    nom: str
    installee: str = ""
    disponible: str = ""
    #: `None` : on ne sait pas — version installée illisible, ou source
    #: injoignable. Jamais présenté comme « à jour ».
    a_jour: Optional[bool] = None
    details: list[str] = field(default_factory=list)
    #: Pourquoi on ne peut pas mettre à jour **ce** composant, même si les
    #: conditions générales (aucun bail, aucune campagne) sont réunies.
    bloque: str = ""
    erreur: str = ""
    verifie_le: float = 0.0
    #: La source est éteinte, pas en panne : on redemande dans l'heure, sans alarmer.
    reessayer: bool = False
    #: Seulement annoncé : c'est le système qui l'installe, pas Hermes OS.
    annonce: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _executer(cmd: list[str], *, cwd: Optional[Path] = None, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, encoding="utf-8", errors="replace")


def _git(depot: Path, *args: str, timeout: float = 60) -> str:
    r = _executer(["git", *args], cwd=depot, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} : {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()


# ── Hermes OS ────────────────────────────────────────────────────────

def version_au_commit(depot: Path, ref: str) -> str:
    source = _git(depot, "show", f"{ref}:backend/maj/version.py")
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', source, re.MULTILINE)
    return m.group(1) if m else "?"


def chez_l_auteur() -> bool:
    """`publication.py` n'est pas livré aux autres ; et chez l'auteur, c'est sa clé qui fait foi."""
    try:
        from backend.maj import publication
    except ImportError:
        return False
    return publication.est_l_auteur()


def derniere_version_publiee(depot: Path) -> str:
    """L'étiquette de la dernière version publiée, vide s'il n'y en a pas."""
    from backend.maj.exe import rang

    connues = [t for t in _git(depot, "tag", "--list", "version-*").split() if ETIQUETTE.match(t)]
    return max(connues, key=lambda t: rang(ETIQUETTE.match(t)[1]), default="")


def reference_a_suivre(depot: Path = INSTALLATION) -> str:
    """Ce que cette installation suit : `origin/main` chez l'auteur, la dernière version publiée ailleurs, vide s'il n'y en a pas.

    Une seule réponse pour l'écran et le terminal : jusqu'au 2026-12-31, `python -m installer mettre-a-jour` prenait `origin/main`
    chez tout le monde, donc du code que personne n'avait publié."""
    return "origin/main" if chez_l_auteur() else derniere_version_publiee(depot)


def verifier_hermes_os(depot: Path = INSTALLATION, *, distant: str = "", fetch: bool = True) -> EtatComposant:
    """L'auteur suit `origin/main`. Les autres suivent les versions publiées : un envoi sur `main` n'en est pas une."""
    from backend.maj import exe

    if exe.fiche_installee(depot) is not None:
        return exe.verifier(racine=depot)
    e = EtatComposant(HERMES_OS, NOMS[HERMES_OS], verifie_le=time.time())
    try:
        if fetch:
            _git(depot, "fetch", "--quiet", "--tags", "origin", timeout=90)
        distant = distant or reference_a_suivre(depot)
        if not distant:
            e.installee = e.disponible = f"{version_au_commit(depot, 'HEAD')} ({_git(depot, 'rev-parse', 'HEAD')[:9]})"
            e.a_jour = True
            e.details.append("aucune version publiée pour l'instant")
            return e
        tete = _git(depot, "rev-parse", "HEAD")
        cible = _git(depot, "rev-parse", f"{distant}^{{commit}}")
        e.installee = f"{version_au_commit(depot, 'HEAD')} ({tete[:9]})"
        e.disponible = f"{version_au_commit(depot, cible)} ({cible[:9]})"
        nouveaux = int(_git(depot, "rev-list", "--count", f"{tete}..{cible}"))
        if nouveaux == 0:
            e.a_jour = True
            e.disponible = e.installee
            return e
        e.a_jour = False
        e.details.append(f"{nouveaux} commit(s) sur {distant}")
        if _executer(["git", "merge-base", "--is-ancestor", tete, cible], cwd=depot).returncode != 0:
            e.bloque = (f"la branche locale a divergé de {distant} : seule l'avance rapide est une "
                        "mise à jour, une fusion est une décision humaine")
        elif _git(depot, "status", "--porcelain", "--untracked-files=no"):
            e.bloque = ("des fichiers suivis sont modifiés : le retour arrière passerait par "
                        "git reset --hard et détruirait ce travail — commiter d'abord")
        for chemin in ("requirements.txt", "frontend/package-lock.json"):
            if _git(depot, "diff", "--name-only", tete, cible, "--", chemin):
                e.details.append(f"dépendances à réinstaller : {chemin}")
    except Exception as exc:  # noqa: BLE001 — dit, jamais avalé
        e.erreur = str(exc)
    return e


# ── Hermes Agent ─────────────────────────────────────────────────────

def racine_agent() -> Path:
    base = os.environ.get("HERMES_HOME")
    return (Path(base) if base else Path.home() / ".hermes") / "hermes-agent"


# Majeure sur 1 à 3 chiffres : l'agent a publié sous deux schémas, la semver
# `v0.22.5` et, avant elle, des tags calendaires `v2026.9.24` (année.mois.jour).
# Lus comme des versions, ceux-ci passaient pour « 2026.9.24 > 0.22.5 » et le
# cockpit annonçait une mise à jour vers un tag vieux de plusieurs semaines
# (constaté le 2026-10-23, avis « v0.22.5 → v2026.9.24 »).
_RELEASE = re.compile(r"^v(\d{1,3})\.(\d+)\.(\d+)$")


def derniere_release(tags: list[str]) -> Optional[str]:
    """La plus haute `vX.Y.Z` — ni `rc`, ni `canary`, ni `abandoned`."""
    releases = [(tuple(int(x) for x in m.groups()), t) for t in tags if (m := _RELEASE.match(t.strip()))]
    return max(releases)[1] if releases else None


def _cle_release(tag: str) -> tuple[int, ...]:
    m = _RELEASE.match(tag)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def version_agent_installee(racine: Path) -> str:
    """La release du checkout (`git describe --exact-match`), sinon la
    version que déclare `pyproject.toml`."""
    r = _executer(["git", "describe", "--tags", "--exact-match", "--match", "v*", "HEAD"], cwd=racine)
    if r.returncode == 0 and _RELEASE.match(r.stdout.strip()):
        return r.stdout.strip()
    try:
        m = re.search(r'^version\s*=\s*"([^"]+)"', (racine / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
        return f"v{m.group(1)}" if m else ""
    except OSError:
        return ""


def verifier_agent(racine: Optional[Path] = None, *, fetch: bool = True) -> EtatComposant:
    racine = racine or racine_agent()
    e = EtatComposant(HERMES_AGENT, NOMS[HERMES_AGENT], verifie_le=time.time())
    try:
        if not (racine / ".git").exists():
            e.erreur = f"pas de checkout git sous {racine}"
            return e
        if fetch:
            _git(racine, "fetch", "--quiet", "--tags", "origin", timeout=120)
        e.installee = version_agent_installee(racine)
        cible = derniere_release(_git(racine, "tag", "--list", "v*").splitlines())
        if not cible:
            e.erreur = "aucune release vX.Y.Z publiée trouvée"
            return e
        e.disponible = cible
        if not _RELEASE.match(e.installee):
            e.details.append("version installée illisible : le checkout n'est pas sur une release")
        else:
            e.a_jour = _cle_release(e.installee) >= _cle_release(cible)
        sale = _git(racine, "status", "--porcelain", "--untracked-files=no")
        if sale and e.a_jour is False:
            e.bloque = ("le checkout de l'agent a des modifications locales non commitées ("
                        + ", ".join(l[3:] for l in sale.splitlines()[:3])
                        + ") : les écarter ou les commiter d'abord, rien n'est jeté ici")
    except Exception as exc:  # noqa: BLE001
        e.erreur = str(exc)
    return e


# ── llama.cpp ────────────────────────────────────────────────────────

_VERSION_LLAMA = re.compile(r"version: (\d+)\.(\d+)\.(\d+)\S* \(build (\d+), commit ([0-9a-f]+|unknown)\)")
NOM_MARQUEUR = "hermes-build.json"


@dataclass(frozen=True)
class BuildLlama:
    version: tuple[int, int, int]
    build: int
    commit: str

    @property
    def libelle(self) -> str:
        v = "v" + ".".join(map(str, self.version))
        return f"{v} (build {self.build}, {self.commit[:10]})" if self.build else f"{v}-dev"


def marqueur_de(binaire: str) -> Path:
    """`<checkout>/hermes-build.json`, à côté du `build/bin/llama-server`."""
    return Path(binaire).resolve().parent.parent.parent / NOM_MARQUEUR


def lire_build(binaire: str) -> Optional[BuildLlama]:
    """La version du binaire. Un binaire compilé hors d'un checkout git
    répond `build 0, commit unknown` mais garde sa version (`0.4.0-dev`) ;
    un build produit par la mise à jour porte en plus un marqueur, qui
    prime parce qu'il nomme la release exacte."""
    try:
        d = json.loads(marqueur_de(binaire).read_text(encoding="utf-8"))
        return BuildLlama(tuple(int(x) for x in d["version"]), int(d.get("build", 0)), str(d.get("commit", "")))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        r = _executer([binaire, "--version"], timeout=30)
        m = _VERSION_LLAMA.search((r.stdout or "") + (r.stderr or ""))
    except (OSError, subprocess.SubprocessError):
        m = None
    if not m:
        return None
    g = m.groups()
    return BuildLlama((int(g[0]), int(g[1]), int(g[2])), int(g[3]), g[4])


_RELEASE_LLAMA = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def derniere_release_llamacpp(lire: Callable[[], dict] | None = None) -> str:
    """La dernière release **stable** (`vX.Y.Z`). Les `bNNNN` sont des
    pré-releases publiées plusieurs fois par jour : les suivre, ce serait
    recompiler 25 minutes pour un commit qu'aucune release n'a retenu."""
    def _lire() -> dict:
        req = urllib.request.Request(RELEASES_LLAMACPP, headers={"Accept": "application/vnd.github+json",
                                                                  "User-Agent": "hermes-os"})
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 — URL constante
            return json.loads(r.read())
    tag = str((lire or _lire)().get("tag_name") or "")
    if not _RELEASE_LLAMA.match(tag):
        raise RuntimeError(f"tag de release inattendu : {tag!r}")
    return tag


def cle_release_llamacpp(tag: str) -> tuple[int, int, int]:
    m = _RELEASE_LLAMA.match(tag)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)  # type: ignore[return-value]


def outils_manquants() -> list[str]:
    return [o for o in OUTILS_COMPILATION if not shutil.which(o)]


def verifier_llamacpp(binaire: Optional[str] = None, *, lire_release: Callable[[], dict] | None = None) -> EtatComposant:
    from backend.core.config import get_settings

    binaire = binaire or get_settings().llamacpp_binary
    e = EtatComposant(LLAMACPP, NOMS[LLAMACPP], verifie_le=time.time())
    build = lire_build(binaire)
    e.installee = build.libelle if build else "inconnue"
    if build is None:
        e.details.append(f"{binaire} ne dit pas sa version")
    try:
        tag = derniere_release_llamacpp(lire_release)
        e.disponible = tag
        if build:
            # `0.4.0-dev` précède `v0.4.0` : un -dev n'est à jour que
            # d'une release strictement plus ancienne.
            cible = cle_release_llamacpp(tag)
            e.a_jour = build.version > cible or (build.version == cible and build.build > 0
                                                 and marqueur_de(binaire).exists())
    except Exception as exc:  # noqa: BLE001
        e.erreur = f"releases GitHub injoignables : {exc}"
    manquants = outils_manquants()
    if manquants and e.a_jour is not True:
        e.bloque = "recompilation impossible, outils absents : " + ", ".join(manquants)
    if e.a_jour is False:
        e.details.append("recompilation ~25 min avec GGML_CUDA_FA_ALL_QUANTS, testée sur la carte "
                         "avant bascule ; les mesures de la campagne ont été faites sur l'ancien binaire")
    return e


# ── Strata ───────────────────────────────────────────────────────────

def verifier_strata(*, lire_tags: Callable[[], str] | None = None) -> EtatComposant:
    from backend.maj import strata

    e = EtatComposant(STRATA, NOMS[STRATA], verifie_le=time.time())
    installee = strata.version_installee()
    e.installee = installee or "inconnue"
    if not installee:
        e.details.append(f"{strata.moteur_servi()}/VERSION illisible")
    try:
        tag = strata.derniere_release(lire_tags)
        e.disponible = tag
        if installee:
            e.a_jour = strata.cle_version(installee) >= strata.cle_version(tag)
    except Exception as exc:  # noqa: BLE001
        e.erreur = f"tags GitHub injoignables : {exc}"
    manquants = outils_manquants()
    if manquants and e.a_jour is not True:
        e.bloque = "recompilation impossible, outils absents : " + ", ".join(manquants)
    if e.a_jour is False:
        e.details.append("recompilation ~8 min, chaque modèle essayé avant bascule ; les notes des bancs restent")
    return e


def _verifier_graphify() -> EtatComposant:
    from backend.maj import graphify

    return graphify.verifier()


def _verifier_obsidian() -> EtatComposant:
    from backend.maj import graphify

    return graphify.verifier_obsidian()


VERIFICATEURS: dict[str, Callable[[], EtatComposant]] = {
    HERMES_OS: verifier_hermes_os,
    HERMES_AGENT: verifier_agent,
    LLAMACPP: verifier_llamacpp,
    STRATA: verifier_strata,
    GRAPHIFY: _verifier_graphify,
    OBSIDIAN: _verifier_obsidian,
}


def verificateurs() -> dict[str, Callable[[], EtatComposant]]:
    """L'agent, les moteurs et Graphify viennent avec Hermes OS, à la version essayée ensemble : les proposer à part offrirait un
    agent jamais testé avec lui. Seul l'auteur les voit, pour les essayer ; un `.exe` jamais, même le sien."""
    from backend.maj import exe

    seul = exe.fiche_installee(INSTALLATION) is not None or not chez_l_auteur()
    return {HERMES_OS: verifier_hermes_os} if seul else VERIFICATEURS
