"""Hermes OS installé par le `.exe` : savoir qu'une version est publiée, la recevoir, passer la main à `installer/maj_windows.py`.

Le `.exe` n'a pas de dépôt git : `composants.verifier_hermes_os` interroge une page de téléchargement. Chaque version y est une
« release » GitHub qui porte deux fichiers, l'installeur et `derniere.json` (`packaging/windows/publier.py`).

Deux canaux sur la même page. `essai` : tout ce qui a passé l'essai d'installation. `stable` : ce que l'opérateur a validé ensuite,
le **même fichier**, dont seule la marque « préversion » est retirée.

Une copie qui connaît une source signée (`versions_signees.py`) lit celle-là, et n'a ni page ni canal.

L'empreinte protège d'un téléchargement abîmé ou échangé en route. Elle vient de la même page que le fichier : elle ne protège pas
d'un compte GitHub volé. Seule une signature le ferait (ROADMAP 2.4).
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from backend.maj import composants as _c
from backend.maj import versions_signees

NOM_EXE = "HermesOS-Installation.exe"
NOM_FICHE = "derniere.json"
CANAUX = ("stable", "essai")
#: Au-delà, le programme de mise à jour n'écrit plus : il est mort.
SILENCE_MAX_S = 90


def fiche_installee(racine: Path = _c.INSTALLATION) -> Optional[dict]:
    """`paquet.json`, écrit par `packaging/windows/assembler.py`. Absent : une copie git, l'autre chemin."""
    try:
        return json.loads((racine / "paquet.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rang(version: str) -> tuple[int, ...]:
    """`2026.12.25.41` : la date, puis le numéro de fabrication. `version.Version` s'arrête à trois nombres."""
    return tuple(int(m) if m.isdigit() else 0 for m in (version or "").split("."))


def dossier() -> Path:
    from backend.core import etat

    d = etat.racine() / "maj"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fichier_canal() -> Path:
    from backend.core import etat

    return etat.chemin("config", "maj", "canal")


def canal() -> str:
    try:
        choisi = _fichier_canal().read_text(encoding="utf-8").strip()
    except OSError:
        choisi = ""
    return choisi if choisi in CANAUX else "stable"


def choisir_canal(nom: str) -> str:
    if nom not in CANAUX:
        raise ValueError(f"canal inconnu : {nom}")
    _fichier_canal().write_text(nom, encoding="utf-8")
    return nom


def _json(adresse: str) -> object:
    requete = urllib.request.Request(adresse, headers={"User-Agent": "HermesOS", "Accept": "application/json"})
    with urllib.request.urlopen(requete, timeout=30) as r:
        return json.load(r)


def derniere(depot: str, nom_canal: str, *, lire: Callable[[str], object] = _json) -> Optional[dict]:
    """La plus haute version complète du canal, avec l'adresse de son installeur."""
    candidates = []
    for r in lire(f"https://api.github.com/repos/{depot}/releases?per_page=30"):  # type: ignore[union-attr]
        fichiers = {a["name"]: a["browser_download_url"] for a in r.get("assets", []) if a.get("state", "uploaded") == "uploaded"}
        if r.get("draft") or (nom_canal == "stable" and r.get("prerelease")) or not {NOM_EXE, NOM_FICHE} <= fichiers.keys():
            continue
        candidates.append((rang(str(r.get("tag_name", "")).lstrip("v")), fichiers))
    if not candidates:
        return None
    _, fichiers = max(candidates, key=lambda c: c[0])
    fiche = dict(lire(fichiers[NOM_FICHE]))  # type: ignore[call-overload]
    if not (isinstance(fiche.get("sha256"), str) and len(fiche["sha256"]) == 64 and fiche.get("version") and int(fiche.get("taille") or 0) > 0):
        raise ValueError("fiche de version incomplète")
    return {**fiche, "adresse": fichiers[NOM_EXE]}


# ── Un fichier reçu à la main ─────────────────────────────────────────────

def _versions(fichiers: list[Path]) -> dict[Path, str]:
    """La version écrite dans chaque `.exe` par Inno Setup, et seulement s'il se dit « Hermes OS »."""
    from installer.windows import _litteral, commande_powershell

    if os.name != "nt" or not fichiers:
        return {}
    script = "\n".join(f"$v = (Get-Item -LiteralPath {_litteral(f)}).VersionInfo; \"$($v.ProductName)\".Trim() + '|' + \"$($v.FileVersion)\".Trim()"
                       for f in fichiers)
    r = subprocess.run(commande_powershell(script), capture_output=True, text=True, errors="replace", timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8")
    lignes = [l.strip() for l in r.stdout.splitlines() if "|" in l]
    if len(lignes) != len(fichiers):
        return {}
    return {f: l.split("|", 1)[1] for f, l in zip(fichiers, lignes) if l.startswith("Hermes OS|")}


def recue(racine: Path = _c.INSTALLATION, *, accueil: Optional[Path] = None,
          versions: Callable[[list[Path]], dict[Path, str]] = _versions) -> Optional[tuple[str, Path]]:
    """Le `.exe` le plus récent des Téléchargements ou du Bureau, s'il est plus récent que la version en place.

    Le même chemin qu'une version publiée : copie, installation, contrôle, retour arrière. Relancé à la main, il n'a rien de tout cela.
    """
    accueil = accueil or Path.home()
    fichiers = [f for d in ("Downloads", "Desktop") for f in sorted((accueil / d).glob("HermesOS-Installation*.exe")) if f.is_file()]
    ici = rang(str((fiche_installee(racine) or {}).get("version") or ""))
    neuves = [(rang(v), v, f) for f, v in versions(fichiers).items() if rang(v) > ici]
    if not neuves:
        return None
    _, version, fichier = max(neuves, key=lambda n: n[0])
    return version, fichier


def source_signee(racine: Path = _c.INSTALLATION) -> str:
    return str((fiche_installee(racine) or {}).get("source") or "")


def _verifier_signee(e: _c.EtatComposant, source: str, lire: Callable[[str], object]) -> _c.EtatComposant:
    try:
        fiche = versions_signees.derniere(source, lire=lire)
    except versions_signees.SignatureInvalide as exc:
        e.erreur = str(exc)
        return e
    except (OSError, ValueError, http.client.HTTPException):  # l'adresse est secrète : elle n'est pas dans le message
        e.reessayer = True
        e.details = ["L'ordinateur qui publie les versions ne répond pas, il est sans doute éteint. Nouvel essai dans une heure."]
        return e
    e.a_jour = rang(e.installee) >= rang(str(fiche["version"]))
    e.disponible = e.installee if e.a_jour else str(fiche["version"])
    if not e.a_jour:
        e.details = [str(n) for n in fiche.get("nouveautes", [])][:12]
    return e


def verifier(*, lire: Callable[[str], object] = _json, racine: Path = _c.INSTALLATION) -> _c.EtatComposant:
    e = _c.EtatComposant(_c.HERMES_OS, _c.NOMS[_c.HERMES_OS], verifie_le=time.time())
    ici = fiche_installee(racine) or {}
    e.installee = str(ici.get("version") or "inconnue")
    depot = str(ici.get("depot") or "")
    locale = recue(racine)
    if locale:
        e.a_jour, e.disponible = False, locale[0]
        e.details = [f"Fichier reçu : {locale[1].name}. Il n'est pas signé : ne continue que si tu connais la personne qui te l'a envoyé."]
        return e
    if source := source_signee(racine):
        return _verifier_signee(e, source, lire)
    if not depot:
        e.erreur = "aucune page de téléchargement, et aucune version plus récente dans tes Téléchargements ni sur ton Bureau"
        return e
    try:
        fiche = derniere(depot, canal(), lire=lire)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        e.erreur = f"page de téléchargement injoignable ou illisible : {exc}"
        return e
    if fiche is None:
        e.a_jour, e.disponible = True, e.installee
        e.details.append(f"aucune version publiée sur le canal « {canal()} »")
        return e
    e.a_jour = rang(e.installee) >= rang(str(fiche["version"]))
    e.disponible = e.installee if e.a_jour else str(fiche["version"])
    if not e.a_jour:
        e.details = [str(n) for n in fiche.get("nouveautes", [])][:12]
    return e


def telecharger(fiche: dict, cible: Path, noter: Callable[[str], None], *,
                ouvrir: Callable[..., object] = urllib.request.urlopen) -> Path:
    """Reprend un téléchargement coupé. Le nom définitif n'existe qu'une fois l'empreinte vérifiée."""
    from installer.maj_windows import empreinte

    taille, sha = int(fiche["taille"]), str(fiche["sha256"]).lower()
    if cible.is_file() and cible.stat().st_size == taille and empreinte(cible) == sha:
        return cible
    partiel = cible.with_suffix(f".{sha[:12]}.part")
    for ancien in cible.parent.glob("*.part"):
        if ancien != partiel:
            ancien.unlink(missing_ok=True)
    palier = -1
    for essai in range(5):
        deja = partiel.stat().st_size if partiel.exists() else 0
        if deja >= taille:
            break
        entetes = {"User-Agent": "HermesOS", **({"Range": f"bytes={deja}-"} if deja else {})}
        try:
            with ouvrir(urllib.request.Request(fiche["adresse"], headers=entetes), timeout=60) as r:  # type: ignore[attr-defined]
                if deja and getattr(r, "status", 200) != 206:  # le serveur repart de zéro : nous aussi
                    deja = 0
                with partiel.open("ab" if deja else "wb") as f:
                    while bloc := r.read(1 << 20):
                        f.write(bloc)
                        deja += len(bloc)
                        if deja > taille:
                            raise ValueError("le fichier reçu est plus gros qu'annoncé")
                        if deja * 10 // taille > palier:
                            palier = deja * 10 // taille
                            noter(f"Téléchargement : {palier * 10} % de {taille / 1e6:.0f} Mo")
        except (OSError, urllib.error.URLError) as exc:
            noter(f"Téléchargement coupé ({exc}), reprise")
            time.sleep(min(2 ** essai, 15))
    if not partiel.exists() or partiel.stat().st_size != taille:
        raise RuntimeError("téléchargement incomplet : la reprise se fera à la prochaine tentative")
    if empreinte(partiel) != sha:
        partiel.unlink()
        raise RuntimeError("l'empreinte du fichier reçu n'est pas celle qui est publiée : il a été effacé")
    os.replace(partiel, cible)
    return cible


# ── Passer la main ───────────────────────────────────────────────────────

def preparer(op: str, fiche: dict, exe: Path, *, racine: Path = _c.INSTALLATION) -> Path:
    """La copie de Python et de `installer/` d'où tournera la mise à jour, et son ordre."""
    from backend.core import etat

    travail = dossier()
    outil = travail / "programme"
    shutil.rmtree(outil, ignore_errors=True)
    shutil.copytree(racine / "outils" / "python", outil / "python", ignore=shutil.ignore_patterns("site-packages", "__pycache__"))
    shutil.copytree(racine / "installer", outil / "installer", ignore=shutil.ignore_patterns("__pycache__"))
    (travail / "suivi.json").unlink(missing_ok=True)
    ordre = travail / "ordre.json"
    ordre.write_text(json.dumps({
        "op": op, "app": str(racine), "donnees": str(etat.racine()), "exe": str(exe), "sha256": str(fiche["sha256"]).lower(),
        "version": fiche["version"], "travail": str(travail), "suivi": str(travail / "suivi.json")}, ensure_ascii=False), encoding="utf-8")
    return ordre


def lancer(op: str, noter: Callable[[str], None], *, version_attendue: str = "", racine: Path = _c.INSTALLATION) -> None:
    from installer.windows import commande_powershell, script_mise_a_jour

    locale = recue(racine)
    if locale and version_attendue in ("", locale[0]):
        from installer.maj_windows import empreinte

        exe = dossier() / NOM_EXE
        shutil.copyfile(locale[1], exe)  # le vrai peut être déplacé ou effacé pendant la mise à jour
        fiche = {"version": locale[0], "sha256": empreinte(exe)}
        noter(f"Fichier reçu repris : {locale[1].name}")
    elif source := source_signee(racine):
        publiee = versions_signees.derniere(source, lire=_json)
        if (version_attendue and publiee["version"] != version_attendue) or rang(str(publiee["version"])) <= rang(str((fiche_installee(racine) or {}).get("version") or "")):
            raise RuntimeError("la version trouvée a changé depuis la recherche : relancer la recherche")
        fiche, exe = publiee, telecharger(publiee, dossier() / versions_signees.NOM_PAQUET, noter)
        noter("Fichier reçu, signature et empreinte vérifiées")
    else:
        depot = str((fiche_installee(racine) or {}).get("depot") or "")
        publiee = derniere(depot, canal()) if depot else None
        if publiee is None or (version_attendue and publiee["version"] != version_attendue):
            raise RuntimeError("la version trouvée a changé depuis la recherche : relancer la recherche")
        fiche, exe = publiee, telecharger(publiee, dossier() / NOM_EXE, noter)
        noter("Fichier reçu, empreinte vérifiée")
    ordre = preparer(op, fiche, exe, racine=racine)
    r = subprocess.run(commande_powershell(script_mise_a_jour(dossier() / "programme", ordre)), capture_output=True, text=True,
                       errors="replace", timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8")
    if r.returncode:
        raise RuntimeError(f"Windows a refusé la tâche de mise à jour : {(r.stderr or r.stdout).strip()[-300:]}")


def suivi(op: str) -> Optional[dict]:
    """Ce que le programme a écrit pour cette opération, et s'il vit encore."""
    f = dossier() / "suivi.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        age = time.time() - f.stat().st_mtime
    except (OSError, ValueError):
        return None
    return {**d, "vivant": not d.get("fini") and age < SILENCE_MAX_S} if d.get("op") == op else None


def ordre_recent(op: str) -> bool:
    """Entre le lancement de la tâche et sa première ligne, il n'y a pas encore de suivi."""
    f = dossier() / "ordre.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("op") == op and time.time() - f.stat().st_mtime < SILENCE_MAX_S
    except (OSError, ValueError):
        return False
