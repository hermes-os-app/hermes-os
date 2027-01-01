"""Écrire en dehors du projet depuis le chat : ce qui se demande, ce qui ne se demande jamais, et comment revenir.

Jusqu'au 2026-12-24, toute écriture hors du projet était refusée sans carte, décision du 2026-10-08 prise pour les
missions : personne ne les regarde, une question n'aurait eu aucun lecteur. Dans le chat, l'opérateur est là. Mesuré le
2026-12-21 : 21 écritures refusées en une session, dont dix vers le brouillon de l'agent, sans qu'il voie autre chose
que « Edit approval denied ». Désormais, quand quelqu'un écoute, la porte **demande**. Sans personne, elle refuse.

Trois choses restent fermées même à un accord donné : le système, les clés et identifiants, Hermes OS lui-même. Une
carte ne protège que si on la lit ; celles-là ne se rattrapent pas.

Avant chaque écriture accordée dans le chat, le fichier est copié : `annuler` le remet comme il était.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat

_verrou = threading.RLock()
_GARDEES = 300
_TAILLE_MAX = 50 * 1024 * 1024
_SYSTEME = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/dev", "/proc", "/sys", "/run", "/var", "/opt",
            "/root")
if os.name == "nt":  # les mêmes zones sous leurs noms de Windows : un simple accord les ouvrait (2026-12-28)
    _SYSTEME += tuple(v for v in map(os.environ.get, ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")) if v)
#: Mots de passe et cookies des navigateurs, coffre de Windows, et ce qui se lance tout seul à l'ouverture de session.
_FERMES_WINDOWS = ("Local/Google", "Local/Chromium", "Local/BraveSoftware", "Local/Vivaldi", "Local/Microsoft/Edge", "Local/Microsoft/Credentials",
                   "Local/Microsoft/Vault", "Local/1Password", "Roaming/Mozilla", "Roaming/Opera Software", "Roaming/Bitwarden",
                   "Roaming/Microsoft/Credentials", "Roaming/Microsoft/Protect", "Roaming/Microsoft/Crypto", "Roaming/Microsoft/SystemCertificates",
                   "Roaming/Microsoft/Windows/Start Menu/Programs/Startup")


def _fermes() -> list[Path]:
    maison = Path.home()
    return [*(maison / n for n in (".ssh", ".gnupg", ".hermes", ".mozilla", ".claude", ".aws", ".kube", ".password-store",
                                   ".config/hermes-os", ".config/systemd", ".config/BraveSoftware",
                                   ".config/google-chrome", ".config/chromium", ".config/gh",
                                   ".local/share/keyrings")), etat.racine(),
            *(maison / "AppData" / n for n in (_FERMES_WINDOWS if os.name == "nt" else ()))]


def brouillon_de_l_agent() -> Path:
    """Le dossier de travail que Hermes Agent se donne : rien de l'opérateur n'y vit."""
    foyer = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    return Path(foyer).resolve() / "cache" / "scratch"


def est_un_brouillon(cible: Path) -> bool:
    return cible.resolve().is_relative_to(brouillon_de_l_agent())


def refus(cible: Path, *, lecture: bool = False) -> str:
    """Pourquoi ce fichier ne s'écrit pas, même accordé ; « » s'il peut se demander."""
    from backend.security.dossiers_lecture import _code
    from backend.security.choix_outils import dossier_interdit
    from config.hooks.fichiers_sensibles import motif_sensible

    if interdit := dossier_interdit(cible):
        return f"dossier interdit par l'opérateur dans la Garde ({interdit})"

    reel = cible.resolve()
    if any(reel.is_relative_to(s) for s in _SYSTEME):
        return "fichier du système"
    if any(reel.is_relative_to(f.resolve()) for f in _fermes()):
        return "dossier de clés, d'identifiants ou de Hermes OS"
    # Le code qui tourne se change par `amelioration`, sur une copie, avec la suite de tests et un retour arrière.
    if not lecture and any(reel.is_relative_to(c) for c in (_code().resolve(), Path(__file__).resolve().parents[2])):
        return "code de Hermes OS en service (passe par l'action amelioration.commencer)"
    if motif_sensible(str(reel)) or motif_sensible(str(cible)):
        return "fichier de clés ou d'identifiants"
    return ""


# ── Depuis un chat au terminal isolé ─────────────────────────────────────
#
# Le terminal et les outils de fichiers y vivent dans un conteneur : le reste de la machine n'y existe pas, donc aucune
# porte ne pouvait poser la question. L'assistant répondait « hors de mon périmètre » (premier essai réel, 2026-12-24).
# Ces deux fonctions servent `fichiers.lire` et `fichiers.ecrire` du catalogue (`mcp_server/cockpit.py`), sous une carte.

LECTURE_MAX = 7000


def _viser(chemin: str, *, lecture: bool = False) -> Path:
    cible = Path(str(chemin or "").strip()).expanduser()
    if not cible.is_absolute():
        raise ValueError("donne le chemin entier du fichier, ou commence par ~/")
    motif = refus(cible, lecture=lecture)
    if motif:
        raise PermissionError(f"{cible} : {motif}, jamais ouvert à l'assistant")
    return cible.resolve()


def lire_fichier(chemin: str, ligne: int = 1) -> dict[str, Any]:
    """Le texte à partir de `ligne`, borné ; un dossier rend la liste de ce qu'il contient."""
    return lire_texte(_viser(chemin, lecture=True), ligne)


def lire_texte(cible: Path, ligne: int = 1) -> dict[str, Any]:
    if cible.is_dir():
        return {"chemin": str(cible), "contient": sorted(e.name + ("/" if e.is_dir() else "") for e in cible.iterdir())[:200]}
    if not cible.is_file():
        raise FileNotFoundError(f"{cible} n'existe pas")
    if cible.stat().st_size > _TAILLE_MAX:
        raise ValueError(f"{cible} dépasse 50 Mo")
    lignes = cible.read_text(encoding="utf-8").splitlines(keepends=True)
    rendu, fin = "", max(1, ligne) - 1
    while fin < len(lignes) and len(rendu) + len(lignes[fin]) <= LECTURE_MAX:
        rendu += lignes[fin]
        fin += 1
    if not rendu and fin < len(lignes):
        rendu, fin = lignes[fin][:LECTURE_MAX], fin + 1
    return {"chemin": str(cible), "texte": rendu, "lignes": len(lignes), **({"suite": fin + 1} if fin < len(lignes) else {})}


def futur_texte(chemin: str, contenu: str | None = None, ancien: str | None = None, nouveau: str | None = None) -> tuple[Path, str, str]:
    """`(fichier, texte actuel, texte voulu)` ; lève quand la demande ne tient pas. Sert aussi au diff de la carte."""
    cible = _viser(chemin)
    return cible, *remplacer(cible, contenu, ancien, nouveau)


def remplacer(cible: Path, contenu: str | None = None, ancien: str | None = None, nouveau: str | None = None) -> tuple[str, str]:
    """`(texte actuel, texte voulu)`, sans rien écrire."""
    if cible.exists() and not cible.is_file():
        raise ValueError(f"{cible} n'est pas un fichier")
    avant = cible.read_text(encoding="utf-8") if cible.is_file() else ""
    if contenu is not None and ancien is None:
        return avant, contenu
    if not ancien or nouveau is None or contenu is not None:
        raise ValueError("donne `contenu` (tout le fichier), ou `ancien` et `nouveau` (le passage à remplacer)")
    if avant.count(ancien) != 1:
        raise ValueError(f"`ancien` se trouve {avant.count(ancien)} fois dans {cible}, il en faut une")
    return avant, avant.replace(ancien, nouveau)


def ecrire_fichier(chemin: str, contenu: str | None = None, ancien: str | None = None, nouveau: str | None = None) -> dict[str, Any]:
    """Écrit après en avoir gardé une copie. Sans copie, rien n'est écrit : « Annuler » doit toujours tenir."""
    cible, avant, apres = futur_texte(chemin, contenu, ancien, nouveau)
    if cible.is_file() and avant == apres:
        return {"chemin": str(cible), "change": False}
    copie = garder(cible)
    if not copie:
        raise OSError("l'état actuel n'a pas pu être gardé : rien n'a été écrit")
    poser(cible, apres)
    return {"chemin": str(cible), "change": cible.read_text(encoding="utf-8") == apres, "copie": copie}


def poser(cible: Path, apres: str) -> None:
    """D'un seul coup : un arrêt au milieu ne laisse pas un fichier à moitié écrit."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    provisoire = cible.with_name(f".{cible.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        provisoire.write_text(apres, encoding="utf-8")
        if cible.is_file():
            shutil.copymode(cible, provisoire)
        provisoire.replace(cible)
    finally:
        provisoire.unlink(missing_ok=True)


# ── Revenir en arrière ───────────────────────────────────────────────────


def _dossier() -> Path:
    return etat.chemin("config", "copies-avant", "index.json").parent


def _lire() -> list[dict[str, Any]]:
    try:
        lues = json.loads((_dossier() / "index.json").read_text(encoding="utf-8"))
        return [c for c in lues if isinstance(c, dict) and c.get("id")]
    except (OSError, ValueError):
        return []


def _ecrire(copies: list[dict[str, Any]]) -> None:
    index = _dossier() / "index.json"
    provisoire = index.with_suffix(".tmp")
    provisoire.write_text(json.dumps(copies, ensure_ascii=False, indent=1), encoding="utf-8")
    provisoire.replace(index)


def garder(cible: Path, session: str = "") -> str:
    """Copie `cible` avant qu'elle change. Rend l'identifiant de la copie, « » si elle n'a pas pu être faite."""
    try:
        existe = cible.is_file()
        if cible.exists() and not existe:
            return ""
        if existe and cible.stat().st_size > _TAILLE_MAX:
            return ""
        with _verrou:
            identifiant = uuid.uuid4().hex[:12]
            if existe:
                shutil.copy2(cible, _dossier() / identifiant)
            copies = [*_lire(), {"id": identifiant, "chemin": str(cible), "le": time.time(), "session": session,
                                 "existait": existe, "annulee": False}]
            for vieille in copies[:-_GARDEES]:
                (_dossier() / str(vieille["id"])).unlink(missing_ok=True)
            _ecrire(copies[-_GARDEES:])
        return identifiant
    except OSError:
        return ""


def lister(session: str = "", limite: int = 50) -> list[dict[str, Any]]:
    """Les dernières modifications, la plus récente d'abord."""
    return [c for c in reversed(_lire()) if not session or c.get("session") == session][:limite]


def annuler(identifiant: str) -> dict[str, Any]:
    """Remet le fichier comme il était. L'état annulé est gardé à son tour : une annulation s'annule aussi."""
    with _verrou:
        copie = next((c for c in _lire() if c["id"] == identifiant), None)
        if copie is None:
            raise KeyError(identifiant)
        cible = Path(copie["chemin"])
        if not garder(cible, str(copie.get("session") or "")):
            raise OSError("l'état actuel n'a pas pu être gardé : rien n'a été changé")
        if copie["existait"]:
            cible.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_dossier() / identifiant, cible)
        else:
            cible.unlink(missing_ok=True)  # il n'existait pas ; `garder` vient d'en faire une copie
        copies = _lire()
        for c in copies:
            if c["id"] == identifiant:
                c["annulee"] = True
                copie = c
        _ecrire(copies)
    return copie
