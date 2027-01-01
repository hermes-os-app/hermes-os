"""Acquisition gouvernée des dépendances d'une mission (pip, npm).

## Le constat

Le terminal de Hermes Agent tourne dans un conteneur Docker sans réseau
(`config/hooks/terminal_isole.py`). C'est voulu, et ce module n'y touche
pas : ce qui sort de la machine passe par les outils gouvernés de Hermes
OS, jamais par un `curl` dans le conteneur. Conséquence mesurée : une
mission qui avait besoin d'un paquet pip ou npm échouait, faute de tout
moyen de l'obtenir.

## Ce que fait ce module

Pour un projet **autorisé** — racine résolue ici par
`projects.store.authorized_root`, jamais un chemin fourni par le modèle :

1. il lit les manifestes et les lockfiles, et refuse tout ce que la
   politique (`config/dependances.yaml`) ne nomme pas : registre ou index
   non listé, option `--index-url`/`--extra-index-url`/`--find-links`,
   source git, URL ou chemin local, exigence non épinglée, hash ou
   `integrity` absent ;
2. il télécharge **sur l'hôte**, sans exécuter une ligne de code de
   paquet : pip en roues seulement (`--only-binary=:all:` — une sdist se
   construit, et construire exécute `setup.py`), npm avec
   `--ignore-scripts` ; environnement minimal (aucun secret), pas de shell,
   délai borné ;
3. il **revérifie sur le disque** ce qui est arrivé — chaque roue contre le
   hash du lockfile, chaque tarball npm contre son `integrity` — au lieu
   de croire le code de sortie du téléchargeur ;
4. il dépose le résultat sous `<racine>/.hermes/deps/{pip,npm}`, que le
   conteneur voit sous `/workspace/.hermes/deps`, avec un manifeste
   d'empreintes. Une acquisition déjà faite et intacte n'est pas refaite.

C'est l'agent qui installe ensuite, hors-ligne, dans son terminal isolé
(`commande_hors_ligne`). Hermes OS ne lance pas le build : le faire ici
exécuterait le code du projet sur l'hôte, hors du conteneur.

## Refus, échec, et rien entre les deux

Un refus d'Aegis (`verdict` ≠ `allow`) n'est pas un échec : personne n'a
encore autorisé la sortie réseau. Un échec porte un motif typé (`Echec`).
Il n'existe aucun repli permissif : pas de registre de secours, pas de
téléchargement sans hash, et jamais d'activation du réseau du conteneur.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
from urllib.parse import urlsplit

import yaml

from backend.security.aegis_engine import ActionRequest, Verdict
from backend.security.sous_processus import environnement_minimal, executer_groupe
from config.hooks.terminal_isole import MONTAGE

_POLITIQUE = Path(__file__).resolve().parents[2] / "config" / "dependances.yaml"

#: La catégorie Aegis (config/security.yaml). Distincte de `network_call` :
#: la destination n'est pas choisie par l'appelant mais par la politique,
#: et l'action écrit dans le workspace — d'où `path_based`.
ACTION_AEGIS = "acquisition_dependances"

ECOSYSTEMES = ("pip", "npm")

#: Un manifeste plus gros que ceci n'est pas un lockfile qu'on lit en
#: mémoire sur la foi du modèle qui l'a écrit.
_TAILLE_MAX_MANIFESTE = 20 * 1024 * 1024
_SORTIE_MAX = 4000
_NOM_MANIFESTE = "manifeste.json"
_LONGUEURS_HEX = {"sha256": 64, "sha384": 96, "sha512": 128}


class Echec(str, Enum):
    """Pourquoi une acquisition n'a pas eu lieu — jamais « ça n'a pas
    marché » : chaque motif appelle une suite différente."""

    SANS_WORKSPACE = "sans_workspace"
    POLITIQUE_INVALIDE = "politique_invalide"
    AUCUN_MANIFESTE = "aucun_manifeste"
    LOCKFILE_ABSENT = "lockfile_absent"
    LOCKFILE_INCOHERENT = "lockfile_incoherent"
    NON_AUTORISE = "dependance_non_autorisee"
    HASH_MANQUANT = "hash_manquant"
    INTEGRITE = "integrite"
    CHEMIN_REFUSE = "chemin_refuse"
    LIMITE_DEPASSEE = "limite_depassee"
    REGISTRE_INDISPONIBLE = "registre_indisponible"
    PAQUET_INTROUVABLE = "paquet_introuvable"
    SERVICE_EN_PANNE = "service_en_panne"


class AcquisitionRefusee(Exception):
    def __init__(self, echec: Echec, raison: str) -> None:
        super().__init__(raison)
        self.echec = echec
        self.raison = raison


# ── Politique ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Politique:
    dossier: str
    delai_s: int
    taille_max_octets: int
    pip_index: str
    pip_fichiers: tuple[str, ...]
    pip_algorithmes: frozenset[str]
    pip_cible: Mapping[str, Any]
    npm_registre: str
    npm_algorithmes: frozenset[str]


def _https(url: str, quoi: str) -> str:
    morceaux = urlsplit(str(url or ""))
    if morceaux.scheme != "https" or not morceaux.netloc or morceaux.username:
        raise AcquisitionRefusee(
            Echec.POLITIQUE_INVALIDE, f"{quoi} doit être une URL https sans identifiants : {url!r}")
    return str(url)


def charger_politique(chemin: Path | None = None) -> Politique:
    """La politique, validée. Une politique illisible refuse tout : un
    fichier cassé ne doit jamais se lire « aucune restriction »."""
    source = chemin or _POLITIQUE
    try:
        brut = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
        pip = brut["pip"]
        npm = brut["npm"]
        dossier = str(brut["dossier"])
        cible = dict(pip["cible"])
        for cle in ("python_version", "implementation", "abis", "plateformes", "marqueurs"):
            if not cible.get(cle):
                raise KeyError(f"pip.cible.{cle}")
        politique = Politique(
            dossier=dossier,
            delai_s=int(brut.get("delai_s", 900)),
            taille_max_octets=int(brut.get("taille_max_mo", 2048)) * 1024 * 1024,
            pip_index=_https(pip["index"], "pip.index"),
            pip_fichiers=tuple(str(f) for f in pip["fichiers"]),
            pip_algorithmes=frozenset(pip["algorithmes_hash"]) & set(_LONGUEURS_HEX),
            pip_cible=cible,
            npm_registre=_https(npm["registre"], "npm.registre"),
            npm_algorithmes=frozenset(npm["algorithmes_integrite"]) & set(_LONGUEURS_HEX),
        )
    except AcquisitionRefusee:
        raise
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise AcquisitionRefusee(
            Echec.POLITIQUE_INVALIDE, f"politique {source.name} illisible : {exc}") from exc
    relatif = PurePosixPath(politique.dossier)
    if relatif.is_absolute() or ".." in relatif.parts or not relatif.parts:
        raise AcquisitionRefusee(
            Echec.POLITIQUE_INVALIDE, f"`dossier` doit être relatif au workspace : {dossier!r}")
    if not politique.pip_algorithmes or not politique.npm_algorithmes:
        raise AcquisitionRefusee(Echec.POLITIQUE_INVALIDE, "aucun algorithme d'intégrité accepté")
    for nom in politique.pip_fichiers:
        if "/" in nom or "\\" in nom or nom.startswith("."):
            raise AcquisitionRefusee(Echec.POLITIQUE_INVALIDE, f"fichier pip invalide : {nom!r}")
    return politique


# ── Plans : ce que les lockfiles demandent, validé avant tout réseau ──


@dataclass
class Plan:
    ecosysteme: str
    lockfile: str
    #: Empreinte de ce qui détermine le contenu du cache : le lockfile,
    #: et la cible/le registre de la politique. Changer l'image du
    #: conteneur doit invalider les roues téléchargées pour l'ancienne.
    cle: str
    entrees: list[dict[str, Any]] = field(default_factory=list)
    ignorees: int = 0
    #: pip : le requirements réécrit à partir des seules entrées validées —
    #: c'est lui qu'on passe à pip, jamais le fichier du projet, pour
    #: qu'aucune option ne puisse s'y glisser.
    requirements_assaini: str = ""
    fichiers_source: dict[str, bytes] = field(default_factory=dict)


def _lire_manifeste(racine: Path, nom: str) -> bytes | None:
    chemin = racine / nom
    if not chemin.exists() and not chemin.is_symlink():
        return None
    # Le workspace appartient à l'agent : un `package-lock.json` qui serait
    # un lien vers un fichier de l'hôte ferait lire — et citer dans un
    # message d'erreur — ce que personne n'a autorisé.
    if chemin.is_symlink() or not chemin.is_file():
        raise AcquisitionRefusee(Echec.CHEMIN_REFUSE, f"{nom} n'est pas un fichier ordinaire")
    if chemin.stat().st_size > _TAILLE_MAX_MANIFESTE:
        raise AcquisitionRefusee(Echec.LIMITE_DEPASSEE, f"{nom} dépasse {_TAILLE_MAX_MANIFESTE} octets")
    return chemin.read_bytes()


def _cle(contenus: list[bytes], politique_partielle: Mapping[str, Any]) -> str:
    h = hashlib.sha256()
    for c in contenus:
        h.update(hashlib.sha256(c).digest())
    h.update(json.dumps(politique_partielle, sort_keys=True, default=str).encode())
    return h.hexdigest()


_HASH = re.compile(r"--hash(?:=|\s+)([A-Za-z0-9]+):([0-9A-Za-z]+)")
_COMMENTAIRE = re.compile(r"(^|\s)#.*$")
_INDICES_SANS_LOCK_PIP = ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
                          "requirements.in", "uv.lock", "poetry.lock")


def _lignes_logiques(texte: str) -> list[tuple[int, str]]:
    lignes: list[tuple[int, str]] = []
    courante, debut = "", 0
    for numero, brute in enumerate(texte.splitlines(), start=1):
        ligne = _COMMENTAIRE.sub("", brute).rstrip()
        if not courante:
            debut = numero
        if ligne.endswith("\\"):
            courante += ligne[:-1] + " "
            continue
        courante += ligne
        if courante.strip():
            lignes.append((debut, courante.strip()))
        courante = ""
    if courante.strip():
        lignes.append((debut, courante.strip()))
    return lignes


def planifier_pip(racine: Path, politique: Politique) -> Plan | None:
    """Le plan pip, ou `None` si le projet n'a rien de Python à acquérir.

    Un projet Python sans lockfile épinglé (`pyproject.toml` seul, un
    `requirements.in`, un `uv.lock` non exporté) est refusé, pas deviné :
    résoudre des versions ici reviendrait à choisir à la place du projet,
    et sans hash on téléchargerait sur la foi du registre."""
    from packaging.markers import InvalidMarker
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.utils import canonicalize_name

    nom = next((f for f in politique.pip_fichiers
                if (racine / f).exists() or (racine / f).is_symlink()), None)
    if nom is None:
        indices = [f for f in _INDICES_SANS_LOCK_PIP if (racine / f).exists()]
        if indices:
            raise AcquisitionRefusee(
                Echec.LOCKFILE_ABSENT,
                f"projet Python ({', '.join(indices)}) sans lockfile épinglé : attendu "
                f"l'un de {', '.join(politique.pip_fichiers)}, chaque exigence en `==` avec "
                "`--hash` (par ex. `uv export --format requirements-txt` ou "
                "`pip-compile --generate-hashes`)")
        return None
    contenu = _lire_manifeste(racine, nom) or b""
    try:
        texte = contenu.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{nom} n'est pas de l'UTF-8") from exc

    environnement = {k: str(v) for k, v in politique.pip_cible["marqueurs"].items()}
    entrees: list[dict[str, Any]] = []
    vus: set[str] = set()
    ignorees = 0
    for numero, ligne in _lignes_logiques(texte):
        ou = f"{nom}:{numero}"
        if ligne == "--require-hashes":
            continue
        hashes = _HASH.findall(ligne)
        reste = _HASH.sub(" ", ligne).strip()
        sans_guillemets = re.sub(r"(['\"]).*?\1", "", reste)
        if re.search(r"(^|\s)-", sans_guillemets):
            raise AcquisitionRefusee(
                Echec.NON_AUTORISE,
                f"{ou} : option refusée ({reste[:120]!r}) — seul l'index de la politique "
                f"({politique.pip_index}) est accepté, et aucune option ne l'est")
        if "://" in reste or reste.startswith(("git+", "file:", ".", "/", "~")):
            raise AcquisitionRefusee(
                Echec.NON_AUTORISE, f"{ou} : source URL, git ou chemin local refusée ({reste[:120]!r})")
        try:
            exigence = Requirement(reste)
        except (InvalidRequirement, InvalidMarker) as exc:
            raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{ou} : exigence illisible ({exc})") from exc
        if exigence.url:
            raise AcquisitionRefusee(Echec.NON_AUTORISE, f"{ou} : référence directe `@ {exigence.url}` refusée")
        specs = list(exigence.specifier)
        if len(specs) != 1 or specs[0].operator != "==" or "*" in specs[0].version:
            raise AcquisitionRefusee(
                Echec.LOCKFILE_INCOHERENT, f"{ou} : {exigence.name} n'est pas épinglé en `==` exact")
        if exigence.marker is not None and not exigence.marker.evaluate(environnement):
            ignorees += 1
            continue
        if not hashes:
            raise AcquisitionRefusee(Echec.HASH_MANQUANT, f"{ou} : {exigence.name} n'a aucun `--hash`")
        valides = []
        for algo, hexa in hashes:
            algo = algo.lower()
            if algo not in politique.pip_algorithmes:
                raise AcquisitionRefusee(Echec.HASH_MANQUANT, f"{ou} : algorithme {algo!r} non accepté")
            if len(hexa) != _LONGUEURS_HEX[algo] or not re.fullmatch(r"[0-9a-fA-F]+", hexa):
                raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{ou} : hash {algo} malformé")
            valides.append((algo, hexa.lower()))
        canon = canonicalize_name(exigence.name)
        if canon in vus:
            raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{ou} : {exigence.name} figure deux fois")
        vus.add(canon)
        entrees.append({"nom": canon, "version": specs[0].version, "hashes": valides})
    if not entrees:
        if ignorees:
            return Plan("pip", nom, "", [], ignorees)
        raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{nom} ne déclare aucune exigence")
    assaini = "".join(
        f"{e['nom']}=={e['version']} " + " ".join(f"--hash={a}:{h}" for a, h in e["hashes"]) + "\n"
        for e in entrees)
    cle = _cle([contenu], {"index": politique.pip_index, "cible": politique.pip_cible})
    return Plan("pip", nom, cle, entrees, ignorees, assaini, {nom: contenu})


_SECTIONS_NPM = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _spec_npm_registre(spec: str) -> bool:
    """Une spécification de version qui se résout dans un registre — pas
    `git+…`, `github:…`, `file:…`, `link:…`, une URL, ni `user/repo`."""
    spec = str(spec).strip()
    if spec.startswith("npm:"):
        # Alias `npm:<nom>@<version>` : seul le nom peut porter un `/`
        # (paquet à portée, `@org/x`) ; la version est jugée comme ailleurs.
        reste = spec[4:]
        arobase = reste.rfind("@")
        spec = reste[arobase + 1:] if arobase > 0 else ""
    return ":" not in spec and "/" not in spec


def _plateforme_npm_compatible(meta: Mapping[str, Any]) -> bool:
    """npm n'installe pas un paquet optionnel d'une autre plateforme ; le
    cache ne le contiendra pas et il ne faut pas le lui reprocher. Hôte et
    conteneur sont tous deux linux/x64/glibc."""
    for cle, valeur in (("os", "linux"), ("cpu", "x64"), ("libc", "glibc")):
        liste = meta.get(cle)
        if not liste:
            continue
        liste = [liste] if isinstance(liste, str) else list(liste)
        if f"!{valeur}" in liste:
            return False
        positifs = [x for x in liste if not str(x).startswith("!")]
        if positifs and valeur not in positifs:
            return False
    return True


def _integrite(sri: str, algorithmes: frozenset[str]) -> tuple[str, str] | None:
    """La plus forte empreinte acceptée d'une chaîne SRI, en hexadécimal."""
    meilleure = None
    ordre = {"sha256": 1, "sha384": 2, "sha512": 3}
    for morceau in str(sri or "").split():
        algo, _, b64 = morceau.partition("-")
        algo = algo.lower()
        if algo not in algorithmes:
            continue
        try:
            brut = base64.b64decode(b64.split("?", 1)[0], validate=True)
        except (binascii.Error, ValueError):
            continue
        if len(brut) * 2 != _LONGUEURS_HEX[algo]:
            continue
        if meilleure is None or ordre[algo] > ordre[meilleure[0]]:
            meilleure = (algo, brut.hex())
    return meilleure


def planifier_npm(racine: Path, politique: Politique) -> Plan | None:
    pj_brut = _lire_manifeste(racine, "package.json")
    lock_brut = _lire_manifeste(racine, "package-lock.json")
    if pj_brut is None and lock_brut is None:
        return None
    if lock_brut is None:
        autres = [f for f in ("npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml")
                  if (racine / f).exists()]
        raise AcquisitionRefusee(
            Echec.LOCKFILE_ABSENT,
            "package.json sans package-lock.json" + (f" ({', '.join(autres)} non pris en charge)"
                                                     if autres else ""))
    if pj_brut is None:
        raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, "package-lock.json sans package.json")
    try:
        pj = json.loads(pj_brut)
        lock = json.loads(lock_brut)
    except ValueError as exc:
        raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"JSON illisible : {exc}") from exc
    if not isinstance(pj, dict) or not isinstance(lock, dict):
        raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, "package.json ou package-lock.json n'est pas un objet")
    paquets = lock.get("packages")
    if int(lock.get("lockfileVersion") or 0) < 2 or not isinstance(paquets, dict):
        raise AcquisitionRefusee(
            Echec.LOCKFILE_INCOHERENT,
            "package-lock.json v1 non pris en charge (champ `packages` absent) : "
            "régénère-le avec npm ≥ 7")
    if pj.get("workspaces"):
        raise AcquisitionRefusee(Echec.NON_AUTORISE, "workspaces npm (paquets locaux liés) non pris en charge")
    racine_lock = paquets.get("") or {}
    for section in _SECTIONS_NPM:
        declare = pj.get(section) or {}
        if not isinstance(declare, dict):
            raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"package.json : `{section}` n'est pas un objet")
        for nom, spec in declare.items():
            if not _spec_npm_registre(spec):
                raise AcquisitionRefusee(
                    Echec.NON_AUTORISE, f"package.json : {nom}@{spec} ne vient pas d'un registre")
        if declare != (racine_lock.get(section) or {}):
            raise AcquisitionRefusee(
                Echec.LOCKFILE_INCOHERENT,
                f"package.json et package-lock.json divergent sur `{section}` : "
                "le lockfile n'est pas celui de ce package.json")

    registre = urlsplit(politique.npm_registre)
    prefixe = registre.path.rstrip("/") + "/"
    entrees: list[dict[str, Any]] = []
    ignorees = 0
    for chemin, meta in paquets.items():
        if chemin == "":
            continue
        if not isinstance(meta, dict):
            raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"entrée {chemin!r} illisible")
        if meta.get("link"):
            raise AcquisitionRefusee(Echec.NON_AUTORISE, f"{chemin} : lien vers un chemin local refusé")
        if not chemin.startswith("node_modules/") and "/node_modules/" not in chemin:
            raise AcquisitionRefusee(Echec.NON_AUTORISE, f"{chemin} : paquet local hors node_modules refusé")
        if meta.get("inBundle"):
            # Livré dans l'archive de son parent, dont l'intégrité couvre la sienne.
            continue
        resolved = meta.get("resolved")
        if not resolved:
            raise AcquisitionRefusee(Echec.LOCKFILE_INCOHERENT, f"{chemin} : `resolved` absent")
        url = urlsplit(str(resolved))
        if (url.scheme != registre.scheme or url.netloc != registre.netloc
                or not url.path.startswith(prefixe) or url.username):
            raise AcquisitionRefusee(
                Echec.NON_AUTORISE,
                f"{chemin} : {resolved} hors du registre autorisé ({politique.npm_registre})")
        if not meta.get("integrity"):
            raise AcquisitionRefusee(Echec.HASH_MANQUANT, f"{chemin} : `integrity` absente")
        integrite = _integrite(meta["integrity"], politique.npm_algorithmes)
        if integrite is None:
            raise AcquisitionRefusee(
                Echec.HASH_MANQUANT,
                f"{chemin} : `integrity` sans algorithme accepté "
                f"({', '.join(sorted(politique.npm_algorithmes))})")
        if meta.get("optional") and not _plateforme_npm_compatible(meta):
            ignorees += 1
            continue
        entrees.append({"chemin": chemin, "version": meta.get("version"),
                        "algo": integrite[0], "empreinte": integrite[1]})
    cle = _cle([pj_brut, lock_brut], {"registre": politique.npm_registre})
    return Plan("npm", "package-lock.json", cle, entrees, ignorees, "",
                {"package.json": pj_brut, "package-lock.json": lock_brut})


_PLANIFICATEURS = {"pip": planifier_pip, "npm": planifier_npm}


def planifier(racine: Path, politique: Politique, ecosysteme: str | None = None) -> list[Plan]:
    if ecosysteme is not None and ecosysteme not in ECOSYSTEMES:
        raise AcquisitionRefusee(
            Echec.NON_AUTORISE, f"écosystème {ecosysteme!r} non pris en charge ({', '.join(ECOSYSTEMES)})")
    noms = (ecosysteme,) if ecosysteme else ECOSYSTEMES
    plans = [p for p in (_PLANIFICATEURS[n](racine, politique) for n in noms) if p is not None]
    if not plans:
        raise AcquisitionRefusee(
            Echec.AUCUN_MANIFESTE,
            "aucun manifeste à la racine du workspace "
            f"({', '.join(politique.pip_fichiers)}, package.json + package-lock.json)")
    return plans


# ── Le dossier de cache : dans le workspace, jamais au bout d'un lien ──


def _dossier_cache(racine: Path, politique: Politique, *, creer: bool = True) -> Path:
    """`<racine>/<dossier>`, créé si besoin, sans traverser de lien.

    Le workspace est écrit par l'agent depuis son conteneur. Un
    `.hermes/deps` remplacé par un lien vers `~/.ssh` ferait écrire — et
    supprimer, au remplacement d'un cache — ce processus de l'hôte là où
    il pointe. On refuse donc tout lien sur le chemin."""
    base = racine.resolve()
    courant = base
    for partie in PurePosixPath(politique.dossier).parts:
        courant = courant / partie
        if courant.is_symlink():
            raise AcquisitionRefusee(Echec.CHEMIN_REFUSE, f"{courant} est un lien symbolique")
        if courant.exists() and not courant.is_dir():
            raise AcquisitionRefusee(Echec.CHEMIN_REFUSE, f"{courant} n'est pas un dossier")
        if creer:
            courant.mkdir(exist_ok=True)
    if not courant.resolve().is_relative_to(base):
        raise AcquisitionRefusee(Echec.CHEMIN_REFUSE, f"{courant} sort du workspace")
    return courant


def _empreintes(dossier: Path) -> dict[str, str]:
    """sha256 de chaque fichier du cache. Un lien dans un cache qu'on
    vient de remplir n'a rien à y faire : il n'est pas suivi, il est refusé."""
    sortie: dict[str, str] = {}
    for chemin in sorted(dossier.rglob("*")):
        if chemin.is_symlink():
            raise AcquisitionRefusee(Echec.INTEGRITE, f"lien symbolique dans le cache : {chemin.name}")
        if chemin.is_file():
            sortie[chemin.relative_to(dossier).as_posix()] = _hash_fichier(chemin, "sha256")
    return sortie


def _hash_fichier(chemin: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with chemin.open("rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def _lire_registre(base: Path) -> dict[str, Any]:
    chemin = base / _NOM_MANIFESTE
    if chemin.is_symlink() or not chemin.is_file():
        return {}
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return donnees if isinstance(donnees, dict) else {}


def _ecrire_registre(base: Path, donnees: dict[str, Any]) -> None:
    temporaire = base / f".{_NOM_MANIFESTE}.{uuid.uuid4().hex}"
    temporaire.write_text(json.dumps(donnees, indent=2, sort_keys=True), encoding="utf-8")
    temporaire.replace(base / _NOM_MANIFESTE)


def _etat_cache(base: Path, plan: Plan) -> str:
    """`pret`, `absent`, `perime` (le lockfile a changé) ou `altere` (un
    fichier manque ou ne correspond plus à son empreinte)."""
    entree = _lire_registre(base).get("ecosystemes", {}).get(plan.ecosysteme)
    dossier = base / plan.ecosysteme
    if not entree or not dossier.is_dir() or dossier.is_symlink():
        return "absent"
    if entree.get("cle") != plan.cle:
        return "perime"
    fichiers = entree.get("fichiers") or {}
    if not fichiers and plan.entrees:
        return "altere"
    for relatif, attendu in fichiers.items():
        chemin = dossier / relatif
        if chemin.is_symlink() or not chemin.is_file() or _hash_fichier(chemin, "sha256") != attendu:
            return "altere"
    return "pret"


def commande_hors_ligne(plan: Plan, politique: Politique) -> str:
    """Ce que l'agent lance dans son terminal isolé. Hermes OS ne le lance
    pas : installer exécute le code des paquets, et c'est au conteneur de
    le contenir."""
    cache = f"{MONTAGE}/{politique.dossier}/{plan.ecosysteme}"
    if plan.ecosysteme == "pip":
        return (f"pip install --no-index --find-links {cache} --require-hashes "
                f"-r {MONTAGE}/{plan.lockfile}")
    return f"npm ci --offline --cache {cache}"


# ── Téléchargement ────────────────────────────────────────────────────


def _commande_pip(politique: Politique, requirements: Path, destination: Path) -> list[str]:
    """Roues seulement, pour l'interpréteur du conteneur, depuis l'index de
    la politique et lui seul. `--isolated` ignore `pip.conf` et les
    variables `PIP_*` : un `index-url` posé ailleurs ne doit rien changer."""
    cible = politique.pip_cible
    commande = ["pip", "download", "--isolated", "--disable-pip-version-check",
                "--no-input", "--no-cache-dir", "--only-binary=:all:", "--no-deps",
                "--require-hashes", "--retries", "2", "--timeout", "30",
                "--index-url", politique.pip_index,
                "--python-version", str(cible["python_version"]),
                "--implementation", str(cible["implementation"])]
    for abi in cible["abis"]:
        commande += ["--abi", str(abi)]
    for plateforme in cible["plateformes"]:
        commande += ["--platform", str(plateforme)]
    commande += ["-r", str(requirements), "-d", str(destination)]
    return [sys.executable, "-m", *commande]


def _commande_npm(politique: Politique, cache: Path, vide_utilisateur: Path,
                  vide_global: Path) -> list[str]:
    """`npm ci` dans un dossier jetable qui ne contient que les deux
    manifestes : le `.npmrc` du projet n'y est pas, celui de l'utilisateur
    et le global sont remplacés par des fichiers vides — deux, pas un :
    npm 11 refuse de charger le même fichier comme `user` et `global`
    (« double-loading config », mesuré le 2026-10-14) — et le registre est
    celui de la politique. `--ignore-scripts` : aucun `preinstall` ni
    `postinstall` ne tourne sur l'hôte. npm vérifie chaque archive contre
    l'`integrity` du lockfile ; on le revérifie quand même ensuite."""
    return ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund",
            "--no-update-notifier", "--logs-max=0",
            "--registry", politique.npm_registre,
            "--cache", str(cache),
            "--userconfig", str(vide_utilisateur), "--globalconfig", str(vide_global)]


_MOTIFS = {
    "pip": (
        (Echec.INTEGRITE, ("DO NOT MATCH THE HASHES", "hash mismatch")),
        (Echec.PAQUET_INTROUVABLE, ("No matching distribution found",
                                    "Could not find a version that satisfies")),
        (Echec.REGISTRE_INDISPONIBLE, ("Failed to establish a new connection",
                                       "Temporary failure in name resolution",
                                       "Network is unreachable", "Max retries exceeded",
                                       "ConnectionError", "Read timed out",
                                       "503 Service", "502 Bad Gateway", "500 Internal")),
        (Echec.SERVICE_EN_PANNE, ("No module named pip",)),
    ),
    "npm": (
        (Echec.INTEGRITE, ("EINTEGRITY",)),
        (Echec.LOCKFILE_INCOHERENT, ("are in sync", "EUSAGE")),
        (Echec.PAQUET_INTROUVABLE, ("E404", "404 Not Found", "ETARGET")),
        (Echec.REGISTRE_INDISPONIBLE, ("ENOTFOUND", "EAI_AGAIN", "ECONNREFUSED",
                                       "ECONNRESET", "ETIMEDOUT", "ENETUNREACH",
                                       "E500", "E502", "E503", "E504")),
    ),
}


def _classer(ecosysteme: str, sortie: str) -> Echec:
    for echec, motifs in _MOTIFS[ecosysteme]:
        if any(m in sortie for m in motifs):
            return echec
    return Echec.SERVICE_EN_PANNE


def _lancer(commande: list[str], *, cwd: Path, delai: int, ecosysteme: str) -> None:
    """Le téléchargeur, sans shell, sans secret, borné — et un code de sortie
    non nul devient un motif typé, jamais une réussite partielle."""
    import subprocess

    try:
        termine = executer_groupe(
            commande, cwd=str(cwd), env=environnement_minimal(), shell=False,
            capture_output=True, timeout=delai)
    except FileNotFoundError as exc:
        raise AcquisitionRefusee(
            Echec.SERVICE_EN_PANNE, f"{commande[0]!r} introuvable sur l'hôte : {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AcquisitionRefusee(
            Echec.REGISTRE_INDISPONIBLE, f"{ecosysteme} : délai de {delai} s dépassé") from exc
    except OSError as exc:
        raise AcquisitionRefusee(Echec.SERVICE_EN_PANNE, f"{ecosysteme} : {exc}") from exc
    if termine.returncode != 0:
        sortie = _texte(termine.stdout) + _texte(termine.stderr)
        raise AcquisitionRefusee(
            _classer(ecosysteme, sortie),
            f"{ecosysteme} a échoué (code {termine.returncode}) : {sortie[-_SORTIE_MAX:].strip()}")


def _texte(flux: Any) -> str:
    if isinstance(flux, bytes):
        return flux.decode("utf-8", errors="replace")
    return str(flux or "")


def _verifier_pip(plan: Plan, dossier: Path) -> None:
    """Chaque roue attendue est là, une seule fois, et son contenu est
    celui que le lockfile épingle. pip le vérifie déjà ; on ne le croit pas
    sur parole — c'est ce fichier-là que le conteneur installera."""
    from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
    from packaging.version import Version

    attendues = {e["nom"]: e for e in plan.entrees}
    trouvees: dict[str, str] = {}
    for chemin in sorted(dossier.iterdir()):
        if chemin.is_symlink() or not chemin.is_file():
            raise AcquisitionRefusee(Echec.INTEGRITE, f"entrée inattendue dans le cache pip : {chemin.name}")
        if not chemin.name.endswith(".whl"):
            raise AcquisitionRefusee(Echec.INTEGRITE, f"{chemin.name} n'est pas une roue (sdist refusée)")
        try:
            nom, version, _, _ = parse_wheel_filename(chemin.name)
        except InvalidWheelFilename as exc:
            raise AcquisitionRefusee(Echec.INTEGRITE, f"nom de roue invalide : {chemin.name}") from exc
        entree = attendues.get(canonicalize_name(nom))
        if entree is None or version != Version(entree["version"]):
            raise AcquisitionRefusee(Echec.INTEGRITE, f"{chemin.name} n'est pas demandé par {plan.lockfile}")
        if entree["nom"] in trouvees:
            raise AcquisitionRefusee(Echec.INTEGRITE, f"deux roues pour {entree['nom']}")
        if not any(_hash_fichier(chemin, algo) == hexa for algo, hexa in entree["hashes"]):
            raise AcquisitionRefusee(
                Echec.INTEGRITE, f"{chemin.name} ne correspond à aucun hash de {plan.lockfile}")
        trouvees[entree["nom"]] = chemin.name
    manquantes = sorted(set(attendues) - set(trouvees))
    if manquantes:
        raise AcquisitionRefusee(
            Echec.INTEGRITE,
            f"pip a répondu 0 mais {len(manquantes)} roue(s) manquent : {', '.join(manquantes[:10])}")


def _verifier_npm(plan: Plan, cache: Path) -> None:
    """Chaque archive du lockfile est dans le cache, à l'adresse que
    cacache dérive de son empreinte, et son contenu a cette empreinte."""
    contenu = cache / "_cacache" / "content-v2"
    manquantes = []
    for entree in plan.entrees:
        hexa = entree["empreinte"]
        chemin = contenu / entree["algo"] / hexa[:2] / hexa[2:4] / hexa[4:]
        if chemin.is_symlink():
            raise AcquisitionRefusee(Echec.INTEGRITE, f"lien symbolique dans le cache npm ({entree['chemin']})")
        if not chemin.is_file():
            manquantes.append(entree["chemin"])
            continue
        if _hash_fichier(chemin, entree["algo"]) != hexa:
            raise AcquisitionRefusee(Echec.INTEGRITE, f"{entree['chemin']} : contenu différent de son `integrity`")
    if manquantes:
        raise AcquisitionRefusee(
            Echec.INTEGRITE,
            f"npm a répondu 0 mais {len(manquantes)} archive(s) manquent au cache : "
            f"{', '.join(manquantes[:10])}")


def _telecharger(plan: Plan, politique: Politique, preparation: Path) -> None:
    if plan.ecosysteme == "pip":
        with tempfile.TemporaryDirectory(prefix="hermes-deps-pip-") as travail:
            requirements = Path(travail) / "requirements.txt"
            requirements.write_text(plan.requirements_assaini, encoding="utf-8")
            _lancer(_commande_pip(politique, requirements, preparation), cwd=Path(travail),
                    delai=politique.delai_s, ecosysteme="pip")
        _verifier_pip(plan, preparation)
        return
    # node_modules se construit dans un dossier jetable de l'hôte, jamais
    # dans le workspace : seul le cache nous intéresse, et `npm ci` efface
    # le node_modules existant.
    with tempfile.TemporaryDirectory(prefix="hermes-deps-npm-") as travail:
        for nom, contenu in plan.fichiers_source.items():
            (Path(travail) / nom).write_bytes(contenu)
        vides = [Path(travail) / ".npmrc-utilisateur", Path(travail) / ".npmrc-global"]
        for vide in vides:
            vide.write_text("", encoding="utf-8")
        _lancer(_commande_npm(politique, preparation, *vides), cwd=Path(travail),
                delai=politique.delai_s, ecosysteme="npm")
    shutil.rmtree(preparation / "_logs", ignore_errors=True)
    _verifier_npm(plan, preparation)


# ── Résultat et point d'entrée ────────────────────────────────────────


@dataclass
class Resultat:
    #: Vrai seulement si chaque écosystème demandé est prêt dans le cache.
    acquis: bool
    project_id: str
    verdict: str = "allow"
    #: `None` sur un refus d'Aegis : ce n'est pas un échec.
    echec: str | None = None
    raison: str = ""
    approval_id: str | None = None
    ecosystemes: list[dict[str, Any]] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


_verrous: dict[str, threading.Lock] = {}
_verrous_garde = threading.Lock()


def _verrou(racine: str) -> threading.Lock:
    with _verrous_garde:
        return _verrous.setdefault(racine, threading.Lock())


def _racine(project_id: str | None) -> Path:
    from backend.projects.store import authorized_root

    racine = authorized_root(project_id)
    if not racine:
        raise AcquisitionRefusee(
            Echec.SANS_WORKSPACE,
            "aucun projet actif et validé ne correspond à ce project_id : il n'y a pas de "
            "workspace où déposer des dépendances, et rien n'a été téléchargé")
    return Path(racine)


def _fiche(plan: Plan, politique: Politique, statut: str) -> dict[str, Any]:
    return {
        "ecosysteme": plan.ecosysteme,
        "lockfile": plan.lockfile,
        "statut": statut,
        "paquets": len(plan.entrees),
        "ignores_hors_plateforme": plan.ignorees,
        "dossier": f"{MONTAGE}/{politique.dossier}/{plan.ecosysteme}",
        "commande_hors_ligne": commande_hors_ligne(plan, politique),
    }


def etat(project_id: str | None, ecosysteme: str | None = None, *,
         politique: Politique | None = None) -> Resultat:
    """Ce que le cache contient pour ce projet, sans rien télécharger.

    Lecture seule dans le workspace autorisé : pas de décision Aegis à
    prendre. `acquis` n'est vrai que si tout est `pret` — un cache absent
    se dit absent, et l'agent sait qu'un build hors-ligne échouerait."""
    try:
        racine = _racine(project_id)
        politique = politique or charger_politique()
        plans = planifier(racine, politique, ecosysteme)
        # Lecture seule : un état ne crée pas le dossier qu'il décrit.
        base = _dossier_cache(racine, politique, creer=False)
    except AcquisitionRefusee as refus:
        return Resultat(False, str(project_id or ""), echec=refus.echec.value, raison=refus.raison)
    fiches = [_fiche(p, politique, _etat_cache(base, p) if p.entrees else "rien_a_acquerir")
              for p in plans]
    pret = all(f["statut"] in ("pret", "rien_a_acquerir") for f in fiches)
    return Resultat(pret, str(project_id or ""), ecosystemes=fiches,
                    raison="" if pret else "cache absent, périmé ou altéré : appelle dependencies_fetch")


def acquerir(aegis: Any, project_id: str | None, ecosysteme: str | None = None, *,
             politique: Politique | None = None) -> Resultat:
    """Acquérir les dépendances d'un projet autorisé. Voir l'en-tête du module."""
    try:
        racine = _racine(project_id)
        politique = politique or charger_politique()
        plans = planifier(racine, politique, ecosysteme)
        # Rien n'est créé avant l'accord d'Aegis — pas même un dossier vide.
        base = _dossier_cache(racine, politique, creer=False)
    except AcquisitionRefusee as refus:
        return Resultat(False, str(project_id or ""), echec=refus.echec.value, raison=refus.raison)

    with _verrou(str(racine)):
        a_faire = [p for p in plans if p.entrees and _etat_cache(base, p) != "pret"]
        fiches = {p.ecosysteme: _fiche(p, politique, "deja_acquis" if p.entrees else "rien_a_acquerir")
                  for p in plans}
        if not a_faire:
            return Resultat(True, str(project_id), ecosystemes=list(fiches.values()),
                            raison="déjà acquis et intact — rien n'a été téléchargé")

        decision = aegis.evaluate(ActionRequest(
            action_type=ACTION_AEGIS,
            description=(
                f"Télécharger les dépendances ({', '.join(p.ecosysteme for p in a_faire)}) "
                f"de {racine} depuis les registres de config/dependances.yaml"),
            target_path=str(racine),
            requesting_agent="dependances",
            project_id=project_id,
            # L'accord porte sur ces lockfiles-là : un lockfile modifié
            # après l'accord demande un nouvel accord.
            discriminants=tuple((p.ecosysteme, p.cle) for p in a_faire),
        ))
        if decision.verdict is not Verdict.ALLOW:
            return Resultat(False, str(project_id), verdict=decision.verdict.value,
                            raison=decision.reason,
                            approval_id=getattr(decision, "approval_id", None),
                            ecosystemes=[{**fiches[p.ecosysteme], "statut": "non_autorise"}
                                         for p in plans])

        try:
            base = _dossier_cache(racine, politique)
        except AcquisitionRefusee as refus:
            return Resultat(False, str(project_id), echec=refus.echec.value, raison=refus.raison)
        registre = _lire_registre(base)
        echec: AcquisitionRefusee | None = None
        for plan in a_faire:
            try:
                _acquerir_un(plan, politique, base, registre)
                fiches[plan.ecosysteme]["statut"] = "acquis"
            except AcquisitionRefusee as refus:
                fiches[plan.ecosysteme].update(statut="echec", echec=refus.echec.value)
                echec = echec or refus
        if echec is not None:
            return Resultat(False, str(project_id), echec=echec.echec.value, raison=echec.raison,
                            ecosystemes=list(fiches.values()))
        return Resultat(True, str(project_id), ecosystemes=list(fiches.values()))


def _acquerir_un(plan: Plan, politique: Politique, base: Path, registre: dict[str, Any]) -> None:
    """Télécharger dans un dossier de préparation, vérifier, puis échanger.

    Le cache en place n'est remplacé qu'après vérification : un
    téléchargement interrompu ne laisse jamais un cache à moitié rempli
    que le manifeste dirait intact."""
    preparation = base / f".preparation-{plan.ecosysteme}-{uuid.uuid4().hex}"
    preparation.mkdir()
    try:
        _telecharger(plan, politique, preparation)
        fichiers = _empreintes(preparation)
        taille = sum((preparation / f).stat().st_size for f in fichiers)
        if taille > politique.taille_max_octets:
            raise AcquisitionRefusee(
                Echec.LIMITE_DEPASSEE,
                f"{plan.ecosysteme} : {taille // (1024 * 1024)} Mo, au-delà de "
                f"{politique.taille_max_octets // (1024 * 1024)} Mo")
        final = base / plan.ecosysteme
        ancien = None
        if final.is_symlink():
            raise AcquisitionRefusee(Echec.CHEMIN_REFUSE, f"{final} est un lien symbolique")
        if final.exists():
            ancien = base / f".ancien-{plan.ecosysteme}-{uuid.uuid4().hex}"
            final.rename(ancien)
        preparation.rename(final)
        if ancien is not None:
            shutil.rmtree(ancien, ignore_errors=True)
        registre.setdefault("ecosystemes", {})[plan.ecosysteme] = {
            "cle": plan.cle,
            "lockfile": plan.lockfile,
            "source": politique.pip_index if plan.ecosysteme == "pip" else politique.npm_registre,
            "acquis_le": datetime.now(timezone.utc).isoformat(),
            "paquets": len(plan.entrees),
            "fichiers": fichiers,
        }
        _ecrire_registre(base, registre)
    finally:
        if preparation.exists() and not preparation.is_symlink():
            shutil.rmtree(preparation, ignore_errors=True)
