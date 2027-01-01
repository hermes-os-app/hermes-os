"""Ce que l'opérateur a autorisé une fois pour toutes, et ce qui n'a jamais eu besoin d'un accord.

Demandé le 2026-12-24 : « j'ai aussi beaucoup de blocages liés à Aegis ». Le terminal local d'un projet de confiance
soumettait **chaque** commande à une carte, `ls` et `git status` compris, et le seul accord un peu large durait trente
minutes. Une carte posée pour rien apprend à cliquer sans lire : c'est la protection qui y perd.

Deux réponses, aucune ne passe par un modèle :

* `lecture_seule` : une commande qui ne fait que lire, dans le projet, passe sans carte ;
* les **règles** : « toujours autoriser cette commande », pour un projet ou partout, écrites par la décision de
  l'opérateur et par rien d'autre, visibles et retirables dans la Garde.

Ce qu'une règle ne couvre jamais, quoi que dise le fichier (`jamais_par_regle`) : une commande de `COMMANDES_SENSIBLES`
(sudo, suppression récursive, git push, ssh…), un chemin hors du projet, et tout ce qui touche à Hermes OS lui-même
(son API et son jeton : un agent qui s'accorderait ses propres accords). Une syntaxe qu'on ne sait pas découper avec
certitude (`$`, `` ` ``, redirection, plusieurs lignes) n'est pas couverte non plus : elle garde sa carte.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat
from config.hermes_agent_hooks.aegis_gate import COMMANDES_SENSIBLES

_verrou = threading.RLock()

#: L'API et l'état de Hermes OS : jamais par une règle, jamais comme lecture.
_HERMES_OS = re.compile(r"api_token|/api/v1|:8000\b|HERMES_OS_|hermes-os[-/]|\.hermes\b|\.claude\b", re.I)

#: Un opérateur du shell entre guillemets ou échappé : `shlex` ne le distingue plus d'un vrai.
_OPERATEUR_CITE = re.compile(r"""["'][();<>|&\s]*[();<>|&][();<>|&\s]*["']|\\[();<>|&]""")

_SEPARATEURS = {"&&", "||", ";", "|"}
_SORTIES_JETEES = re.compile(r"\s*(?:2>&1|[12&]?>\s*/dev/null)(?=\s|$)")

#: Les programmes qui ne font que lire, et les options qui les feraient écrire ou exécuter.
_LECTEURS: dict[str, re.Pattern[str] | None] = {
    **dict.fromkeys(("ls", "pwd", "wc", "head", "tail", "cat", "stat", "du", "df", "grep", "egrep", "fgrep", "diff",
                     "cmp", "echo", "true", "basename", "dirname", "realpath", "which", "cut", "tr", "nl",
                     "md5sum", "sha256sum", "jq")),
    "rg": re.compile(r"^--(pre|host)"),
    "tree": re.compile(r"^-\w*o|^--o"),
    "file": re.compile(r"^-\w*C|^--c"),
    "sort": re.compile(r"^-\w*[oT]|^--(o|c|t)"),
    "find": re.compile(r"^-(exec|ok|delete|fprint|fls)"),
}
_SED_LECTURE = re.compile(r"^\d+(,(\d+|\$))?p$")
_GIT_LECTURE = {"status", "diff", "log", "show", "rev-parse", "ls-files", "blame"}
_GIT_ECRIT = re.compile(r"^--(o|ext|textconv|exec)|^-O")

#: Les commandes dont le début suffit à dire ce qu'elles font : une règle les couvre quels que soient les arguments.
#: Toute autre commande (`python x.py`, `bash …`, `rm …`) ne donne qu'une règle à la lettre près.
_DEBUTS = (
    ("python", "-m", "pytest"), ("python3", "-m", "pytest"), (".venv/bin/python", "-m", "pytest"), ("pytest",),
    ("npm", "test"), ("npm", "run", None), ("npm", "install"), ("npm", "ci"), ("pnpm", "run", None), ("pnpm", "install"),
    ("yarn", "run", None), ("npx", "tsc"), ("npx", "vitest"), ("npx", "eslint"),
    ("cargo", "build"), ("cargo", "test"), ("cargo", "check"), ("go", "build"), ("go", "test"),
    ("git", "add"), ("git", "commit"), ("git", "switch"), ("git", "branch"), ("git", "fetch"), ("git", "pull"),
    ("ruff", "check"), ("ruff", "format"), ("mypy",), ("make", None), ("mkdir",), ("touch",), ("cp",), ("mv",),
)


# ── Lire une commande ────────────────────────────────────────────────────


def _segments(commande: str) -> list[list[str]] | None:
    """La commande découpée en appels simples, `None` dès qu'un doute existe sur ce que le shell en fera."""
    texte = _SORTIES_JETEES.sub(" ", commande or "").strip()
    if not texte or any(c in texte for c in "\n\r`$") or _OPERATEUR_CITE.search(texte):
        return None
    try:
        lecteur = shlex.shlex(texte, posix=True, punctuation_chars=True)
        lecteur.whitespace_split = True
        lecteur.commenters = ""
        mots = list(lecteur)
    except ValueError:
        return None
    segments: list[list[str]] = [[]]
    for mot in mots:
        if mot in _SEPARATEURS:
            segments.append([])
        elif mot and set(mot) <= set("();<>|&"):
            return None
        else:
            segments[-1].append(mot)
    return segments if all(segments) else None


def _dehors(mot: str, cwd: Path, racine: Path) -> bool:
    """Ce mot désigne-t-il un chemin hors du projet, ou un fichier de clés ? Un doute compte comme un oui."""
    from config.hooks.fichiers_sensibles import motif_sensible

    # `--fichier=/etc/x`, `{/etc/x,y}`, `HEAD:.env` : le chemin se cache derrière un signe.
    for morceau in re.split(r"[=,{}:]", mot):
        if not morceau:
            continue
        if morceau.startswith("~") or ".." in morceau.split("/"):
            return True
        chemin = Path(morceau) if morceau.startswith("/") else cwd / morceau
        try:
            # Résolu même quand rien ne porte ce nom : `lien/*` sort du projet si `lien` en sort.
            if not chemin.resolve().is_relative_to(racine) or motif_sensible(str(chemin)):
                return True
            # `.en*` ne se nomme pas `.env`, mais le shell l'y mène.
            if re.search(r"[*?\[]", morceau) and any(motif_sensible(str(cwd / t)) for t in glob.iglob(morceau, root_dir=cwd)):
                return True
        except (OSError, ValueError):
            return True
    return False


def _suit_les_dossiers(segments: list[list[str]], racine: Path) -> list[tuple[list[str], Path]] | None:
    """Chaque appel avec le dossier où il s'exécute ; `None` si un `cd` sort du projet."""
    cwd, sortie = racine, []
    for mots in segments:
        if mots[0] == "cd":
            if len(mots) != 2 or mots[1].startswith("-") or _dehors(mots[1], cwd, racine):
                return None
            cwd = (cwd / mots[1]).resolve()
            continue
        sortie.append((mots, cwd))
    return sortie


def _ne_fait_que_lire(mots: list[str]) -> bool:
    nom, suite = mots[0], mots[1:]
    if nom == "sed":
        return len(suite) >= 2 and suite[0] == "-n" and bool(_SED_LECTURE.match(suite[1])) \
            and not any(m.startswith("-") for m in suite[2:])
    if nom == "git":
        return bool(suite) and suite[0] in _GIT_LECTURE and not any(_GIT_ECRIT.match(m) for m in suite[1:])
    if nom not in _LECTEURS:
        return False
    interdit = _LECTEURS[nom]
    return interdit is None or not any(interdit.match(m) for m in suite)


def _analyser(commande: str, racine: str) -> list[tuple[list[str], Path]] | None:
    """Les appels d'une commande entièrement contenue dans `racine`, sinon `None`."""
    if not racine or _HERMES_OS.search((commande or "").replace(racine, "")):
        return None
    segments = _segments(commande)
    if segments is None:
        return None
    base = Path(racine).resolve()
    appels = _suit_les_dossiers(segments, base)
    if appels is None or any(_dehors(m, cwd, base) for mots, cwd in appels for m in mots[1:]):
        return None
    return appels


_FICHIERS_VUS_MAX = 30_000
_SANS_INTERET = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "target"}


def _projet_a_des_secrets(mots: list[str], cwd: Path) -> bool:
    """Une recherche dans tout un dossier afficherait une clé que `cat` n'a pas le droit d'ouvrir. Un doute compte comme un oui."""
    from config.hooks.fichiers_sensibles import motif_sensible

    nom, suite = mots[0], mots[1:]
    if nom == "git":
        if suite[0] not in ("diff", "log", "show"):
            return False
        from backend.security import git_sur

        try:
            r = subprocess.run(["git", "-C", str(cwd), "ls-files", "-z"], env=git_sur.environnement(cwd), capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError, git_sur.DepotPiege):
            return True
        return any(motif_sensible(str(cwd / f)) for f in r.stdout.split("\0") if f)
    recursif = nom == "rg" or nom in ("grep", "egrep", "fgrep", "diff") and any(
        re.match(r"^-[a-zA-Z]*[rR]|^--(recursive|dereference-recursive|directories)", m) for m in suite)
    if not recursif:
        return False
    vus = 0
    for dossier, sous, fichiers in os.walk(cwd):
        sous[:] = [d for d in sous if d not in _SANS_INTERET]
        vus += len(fichiers)
        if vus > _FICHIERS_VUS_MAX or any(motif_sensible(os.path.join(dossier, f)) for f in fichiers):
            return True
    return False


def lecture_seule(commande: str, racine: str) -> bool:
    """Cette commande ne fait-elle que lire, à l'intérieur du projet, sans pouvoir afficher un fichier de clés ?"""
    appels = _analyser(commande, racine)
    return appels is not None and all(_ne_fait_que_lire(mots) and not _projet_a_des_secrets(mots, cwd) for mots, cwd in appels)


def jamais_par_regle(commande: str, racine: str) -> str:
    """Pourquoi cette commande demandera toujours un accord ; « » si une règle peut la couvrir."""
    sans_racine = (commande or "").replace(racine, ".") if racine else commande or ""
    if COMMANDES_SENSIBLES.search(sans_racine):
        return "commande sensible : elle demande toujours ton accord"
    if _HERMES_OS.search(sans_racine):
        return "elle touche à Hermes OS lui-même"
    if _analyser(commande, racine) is None:
        return "elle sort du projet, ou s'écrit d'une façon qui ne se vérifie pas"
    return ""


def modele_de(commande: str, racine: str) -> str:
    """Ce qu'une règle retiendrait de cette commande : « npm run build … », ou la commande entière. « » si aucune.

    Dans un enchaînement (`cd x && npm test`), la règle porte sur le seul appel qui ne fait pas que lire ; s'il y en a
    plusieurs, sur la commande entière."""
    if jamais_par_regle(commande, racine):
        return ""
    appels = [mots for mots, _ in _analyser(commande, racine) or [] if not _ne_fait_que_lire(mots)]
    if not appels:
        return ""
    if len(appels) == 1:
        mots = appels[0]
        for debut in _DEBUTS:
            if len(mots) >= len(debut) and all(d is None or d == m for d, m in zip(debut, mots)):
                return " ".join(mots[:len(debut)]) + " …"
        return shlex.join(mots)
    return commande.strip()


# ── Les règles écrites ───────────────────────────────────────────────────


def _fichier() -> Path:
    return etat.chemin("config", "regles_permanentes.json")


def _lire() -> list[dict[str, Any]]:
    try:
        lues = json.loads(_fichier().read_text(encoding="utf-8"))
        return [r for r in lues if isinstance(r, dict) and r.get("id") and r.get("modele")]
    except (OSError, ValueError, TypeError):
        return []


def _ecrire(regles: list[dict[str, Any]]) -> None:
    cible = _fichier()
    cible.parent.mkdir(parents=True, exist_ok=True)
    provisoire = cible.with_suffix(".tmp")
    provisoire.write_text(json.dumps(regles, ensure_ascii=False, indent=2), encoding="utf-8")
    provisoire.replace(cible)


def lister() -> list[dict[str, Any]]:
    """Les règles, la dernière utilisée d'abord."""
    return sorted(_lire(), key=lambda r: r.get("derniere_utilisation") or r.get("creee_le") or 0, reverse=True)


def ajouter(commande: str, racine: str, *, partout: bool = False) -> dict[str, Any]:
    """« Toujours autoriser » : la règle que l'opérateur vient d'accorder. `ValueError` si aucune ne peut la couvrir."""
    refus = jamais_par_regle(commande, racine)
    if refus:
        raise ValueError(refus)
    modele = modele_de(commande, racine)
    if not modele:
        raise ValueError("cette commande ne fait que lire : elle passe déjà sans accord")
    projet = "" if partout else str(Path(racine).resolve())
    with _verrou:
        regles = _lire()
        for r in regles:
            if r["modele"] == modele and r.get("projet", "") in ("", projet):
                return r
        # Une règle « partout » rend inutiles celles du même modèle posées projet par projet.
        if partout:
            regles = [r for r in regles if r["modele"] != modele]
        regle = {"id": uuid.uuid4().hex[:12], "modele": modele, "projet": projet, "creee_le": time.time(),
                 "derniere_utilisation": None, "utilisations": 0}
        _ecrire([*regles, regle])
    return regle


def retirer(identifiant: str) -> bool:
    with _verrou:
        regles = _lire()
        restantes = [r for r in regles if r["id"] != identifiant]
        if len(restantes) == len(regles):
            return False
        _ecrire(restantes)
    return True


def _couvre(modele: str, mots: list[str]) -> bool:
    if modele.endswith(" …"):
        debut = modele[:-2].split(" ")
        return mots[:len(debut)] == debut
    return shlex.join(mots) == modele


def couverte(commande: str, racine: str) -> dict[str, Any] | None:
    """La règle qui couvre cette commande, son passage compté ; `None` si l'opérateur doit être consulté."""
    if jamais_par_regle(commande, racine):
        return None
    projet = str(Path(racine).resolve())
    with _verrou:
        regles = _lire()
        miennes = [r for r in regles if r.get("projet", "") in ("", projet)]
        a_couvrir = [mots for mots, _ in _analyser(commande, racine) or [] if not _ne_fait_que_lire(mots)]
        if not a_couvrir:
            return None
        servies = [next((r for r in miennes if _couvre(r["modele"], mots)), None) for mots in a_couvrir]
        entiere = next((r for r in miennes if r["modele"] == commande.strip()), None)
        if entiere is not None:
            servies = [entiere]
        if any(r is None for r in servies):
            return None
        for r in {id(r): r for r in servies if r}.values():
            r["derniere_utilisation"] = time.time()
            r["utilisations"] = int(r.get("utilisations") or 0) + 1
        _ecrire(regles)
        return servies[0]
