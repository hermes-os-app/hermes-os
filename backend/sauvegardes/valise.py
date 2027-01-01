"""Tout dans un fichier, pour reprendre sur un autre PC (proposition 55, 2026-12-26).

La copie du dimanche sert à revenir sur la même machine. Celle-ci déménage : conversations, souvenirs, quotidien, réglages
qui ont un sens ailleurs, dans un seul fichier protégé par une phrase de passe. **Ni modèle, ni clé, ni mot de passe, ni
téléphone relié** : ce qui se retélécharge n'a pas sa place dedans, et un secret ne voyage pas dans un fichier qu'on copie.

La reprise se fait en deux temps. Ici, le fichier est ouvert, vérifié base par base et posé à part, sans toucher à rien. Au
démarrage suivant, avant que le backend n'ouvre ses bases, `appliquer` met en place. Ce qui était là part en quarantaine :
rien n'est effacé, et une reprise interrompue remet tout comme avant.
"""
from __future__ import annotations

import fnmatch
import io
import json
import logging
import os
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Optional
from urllib.parse import quote

from backend.core import etat
from backend.sauvegardes import chiffre, copie

logger = logging.getLogger("hermes_os.sauvegardes.valise")

EXTENSION = ".hermes"
PHRASE_MINI = 10
#: Ce qui fait la mémoire de l'utilisateur. Une liste de ce qui part, et non de ce qui reste : un dossier neuf qui
#: contiendrait un secret ne partirait pas par oubli.
DOSSIERS = ("db", "assistant", "applications", "briefings", "config", "conversation", "factory", "jarvis", "memoire", "papiers", "reunions", "sites", "skills", "workflows")
AGENT = ("state.db", "memories", "skills", "cron", "SOUL.md")
#: Dans ces dossiers, ce qui n'a de sens que sur cette machine, ou ne doit pas en sortir.
SECRETS = ("cle[-_.]*", "cles[-_.]*", "*[-_]cle.*", "*token*", "*jeton*", "*secret*", "*password*", "*auth*.json", "*connexions*.json")
JAMAIS = ("*.env", "*.env.*", ".env*", "config/profil*", "config/copies-avant*", "config/maj*",
          "config/installation.json", "config/sauvegardes.json", "config/llamacpp_overrides.json", "config/qualif_local.json",
          "config/role_overrides*", "config/factory_role_overrides*", "config/dossiers-surveilles.json", "*.avant-*", "*.lock", "*.pid",
          "*.sock", "*.tmp", "*.part", "*/__pycache__/*")
_ENTETE = b"HOSV1"
_VERROU = threading.Lock()
_travail: dict[str, Any] = {"etat": "repos"}


class ValiseImpossible(RuntimeError):
    """Dit à l'utilisateur tel quel."""


def _agent() -> Path:
    return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def _depot() -> Path:
    return etat.racine() / "demenagement"


def _jamais(rel: str) -> bool:
    bas = rel.lower()
    # Un skill parle de jetons sans en contenir : ses fichiers ne se jugent pas à leur nom.
    motifs = JAMAIS if bas.startswith("skills/") else JAMAIS + SECRETS
    return any(fnmatch.fnmatch(bas, m) or fnmatch.fnmatch(bas.rsplit("/", 1)[-1], m) for m in motifs)


def _sous(racine: Path, tetes: tuple[str, ...]) -> Iterator[str]:
    for tete in tetes:
        depart = racine / tete
        if depart.is_symlink():
            continue
        if depart.is_file():
            yield tete
        for base, sous, fichiers in os.walk(depart):
            sous[:] = [d for d in sous if not (Path(base) / d).is_symlink()]
            for f in fichiers:
                p = Path(base) / f
                rel = p.relative_to(racine).as_posix()
                # `Path.is_file` lève sur un lien de Linux vu de Windows (WinError 1920) ; `os.path.isfile` répond non.
                if os.path.isfile(p) and not p.is_symlink() and not _jamais(rel) and not rel.endswith(copie._ANNEXES):
                    yield rel


def contenu() -> list[tuple[Path, str]]:
    return ([(etat.racine() / r, f"hermes-os/{r}") for r in _sous(etat.racine(), DOSSIERS)]
            + [(_agent() / r, f"agent/{r}") for r in _sous(_agent(), AGENT)])


def _conversations(base: Path) -> int:
    try:
        with closing(sqlite3.connect(f"file:{quote(str(base))}?mode=ro", uri=True)) as c:
            return int(c.execute("SELECT count(*) FROM conversation_session").fetchone()[0])
    except sqlite3.Error:
        return 0


def _phrase(brut: str) -> str:
    p = str(brut or "").strip()
    if len(p) < PHRASE_MINI:
        raise ValiseImpossible(f"La phrase de passe fait au moins {PHRASE_MINI} signes. Trois mots suffisent.")
    return p


def _secret(phrase: str, sel: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    # Une phrase humaine se devine : chaque essai doit coûter du temps et de la mémoire (32 Mio).
    return Scrypt(salt=sel, length=32, n=2 ** 15, r=8, p=1).derive(phrase.encode())


def faire(phrase: str, vers: Optional[Path] = None) -> dict[str, Any]:
    phrase = _phrase(phrase)
    dossier = Path(vers) if vers else dossier_de_sortie()
    dossier.mkdir(parents=True, exist_ok=True)
    pris = contenu()
    besoin = sum(p.stat().st_size for p, _ in pris if p.exists())
    if shutil.disk_usage(dossier).free < besoin * 1.1:
        raise ValiseImpossible(f"Il n'y a pas assez de place dans {dossier}.")
    final = dossier / f"Hermes OS {time.strftime('%Y-%m-%d %Hh%M')}{EXTENSION}"
    partiel = final.with_name(final.name + ".partiel")
    # Les bases se recopient sur le disque de l'état : `/tmp` est en mémoire, un gigaoctet y évincerait un modèle.
    _depot().mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=_depot(), prefix="depart-") as tmp, open(partiel, "wb") as f:
            os.chmod(partiel, 0o600)
            sources, bases = [], {}
            for source, nom in pris:
                if nom.endswith(copie._BASES):
                    try:
                        bases[nom] = copie._copier_base(source, Path(tmp) / nom)
                        source = Path(tmp) / nom
                    except sqlite3.Error as exc:
                        raise ValiseImpossible(f"La base {nom} est illisible, la valise serait incomplète : {exc}") from exc
                sources.append((source, nom))
            sel = os.urandom(16)
            f.write(_ENTETE + sel)
            coffre = chiffre._Ecrivain(f, _secret(phrase, sel))
            entete = json.dumps({"version": 1, "le": time.time(), "bases": bases, "fichiers": len(sources),
                                 "conversations": _conversations(Path(tmp) / "hermes-os/db/hermes.db")}, ensure_ascii=False).encode()
            fichiers = 0
            with tarfile.open(fileobj=coffre, mode="w|gz") as t:  # type: ignore[call-overload]
                info = tarfile.TarInfo("manifeste.json")
                info.size = len(entete)
                t.addfile(info, io.BytesIO(entete))
                for source, nom in sources:
                    try:
                        fichiers += copie._ajouter(t, source, nom)
                    except FileNotFoundError:
                        continue  # effacé depuis le relevé
            coffre.finir()
            f.flush()
            os.fsync(f.fileno())
        os.replace(partiel, final)
    finally:
        partiel.unlink(missing_ok=True)
    return {"fichier": str(final), "octets": final.stat().st_size, "fichiers": fichiers, "bases": len(bases)}


def dossier_de_sortie() -> Path:
    for nom in (os.environ.get("XDG_DOWNLOAD_DIR"), Path.home() / "Téléchargements", Path.home() / "Downloads"):
        if nom and Path(nom).is_dir():
            return Path(nom)
    return Path.home()


def trouvees() -> list[dict[str, Any]]:
    """Les valises posées là où on pose un fichier apporté : téléchargements, bureau, dossier personnel, clés et disques."""
    from backend.stockage.disques import autres_disques

    lieux = [dossier_de_sortie(), Path.home() / "Bureau", Path.home() / "Desktop", Path.home()]
    try:
        lieux += [Path(d["point"]) for d in autres_disques(etat.racine())]
    except (OSError, KeyError, TypeError):
        logger.debug("disques illisibles", exc_info=True)
    vus: dict[str, dict[str, Any]] = {}
    for lieu in lieux:
        try:
            for p in lieu.glob(f"*{EXTENSION}"):
                if p.is_file():
                    vus[str(p.resolve())] = {"chemin": str(p.resolve()), "nom": p.name, "octets": p.stat().st_size, "le": p.stat().st_mtime}
        except OSError:
            continue
    return sorted(vus.values(), key=lambda x: -x["le"])


# ── La reprise ─────────────────────────────────────────────────────────


def _permis(nom: str) -> bool:
    """Un nom d'archive ne vaut rien tant qu'il n'est pas dans ce que cette version sait emporter."""
    p = PurePosixPath(nom)
    if p.is_absolute() or ".." in p.parts or "\\" in nom or ":" in nom or len(p.parts) < 2:
        return False
    tetes = DOSSIERS if p.parts[0] == "hermes-os" else AGENT if p.parts[0] == "agent" else ()
    return p.parts[1] in tetes and not _jamais("/".join(p.parts[1:]))


def preparer(fichier: str, phrase: str) -> dict[str, Any]:
    """Ouvre, vérifie, pose à part. Rien de ce qui est en service n'est touché."""
    source = Path(fichier)
    if source.suffix != EXTENSION or not source.is_file():
        raise ValiseImpossible("Ce fichier n'est pas une valise de Hermes OS.")
    if en_attente():
        raise ValiseImpossible("Une reprise attend déjà le prochain démarrage. Annule-la d'abord.")
    entrant = _depot() / "entrant"
    shutil.rmtree(entrant, ignore_errors=True)
    entrant.mkdir(parents=True)
    try:
        with open(source, "rb") as f:
            tete = f.read(len(_ENTETE) + 16)
            if tete[:len(_ENTETE)] != _ENTETE:
                raise ValiseImpossible("Ce fichier n'est pas une valise de Hermes OS.")
            manifeste: dict[str, Any] = {}
            vus = 0
            with tarfile.open(fileobj=chiffre._Lecteur(f, _secret(str(phrase).strip(), tete[len(_ENTETE):])), mode="r|gz") as t:  # type: ignore[call-overload]
                for m in t:
                    if m.name == "manifeste.json" and not manifeste:
                        lu = t.extractfile(m)
                        manifeste = json.loads(lu.read()) if lu else {}
                        if manifeste.get("version") != 1:
                            raise ValiseImpossible("Cette valise vient d'une version plus récente. Mets d'abord Hermes OS à jour ici.")
                    elif m.isfile() and _permis(m.name):
                        t.extract(m, entrant, filter="data")
                        vus += 1
        for nom, lignes in (manifeste.get("bases") or {}).items():
            base = entrant / nom
            with closing(sqlite3.connect(base)) as c:
                sain = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            if not sain or copie._lignes(base) != lignes:
                raise ValiseImpossible(f"La base {nom} est arrivée incomplète. Recopie le fichier depuis l'autre PC.")
        if not vus:
            raise ValiseImpossible("Cette valise est vide.")
        r = {"le": manifeste.get("le"), "fichiers": vus, "conversations": manifeste.get("conversations", 0), "source": source.name,
             "ici": _conversations(etat.racine() / "db" / "hermes.db")}
        # Écrit en dernier : sans lui, un dossier à moitié rempli ne sera jamais appliqué.
        copie._poser(_depot() / "pret.json", r)
        return r
    except BaseException as exc:
        shutil.rmtree(entrant, ignore_errors=True)
        if isinstance(exc, (chiffre.ChiffrementImpossible, tarfile.TarError, EOFError, ValueError, sqlite3.Error)):
            raise ValiseImpossible("La phrase de passe n'est pas la bonne, ou le fichier est abîmé.") from exc
        raise


def en_attente() -> Optional[dict[str, Any]]:
    return copie._json(_depot() / "pret.json") or None


def annuler() -> None:
    (_depot() / "pret.json").unlink(missing_ok=True)
    shutil.rmtree(_depot() / "entrant", ignore_errors=True)


def appliquer() -> Optional[dict[str, Any]]:
    """Au démarrage, backend arrêté. Chaque fichier remplacé part d'abord en quarantaine ; un échec remet tout en place."""
    pret = en_attente()
    if not pret:
        return None
    entrant, faits = _depot() / "entrant", []
    ecart = etat.racine() / "quarantaine" / f"avant-reprise-{time.strftime('%Y-%m-%d-%H%M%S')}"

    def deplacer(de: Path, vers: Path) -> None:
        vers.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(de), str(vers))
        faits.append((de, vers))

    try:
        for p in sorted(x for x in entrant.rglob("*") if x.is_file()):
            rel = p.relative_to(entrant)
            if not _permis(rel.as_posix()):
                continue
            cible = (etat.racine() if rel.parts[0] == "hermes-os" else _agent()).joinpath(*rel.parts[1:])
            # Le journal d'une base remplacée appartient à l'ancienne : rejoué sur la neuve, il l'abîmerait.
            for ancien in (cible, *(cible.with_name(cible.name + s) for s in ("-wal", "-shm", "-journal"))):
                if ancien.exists() and (ancien == cible or cible.name.endswith(copie._BASES)):
                    deplacer(ancien, ecart / ancien.relative_to(etat.racine() if rel.parts[0] == "hermes-os" else _agent())
                             if rel.parts[0] == "hermes-os" else ecart / "agent" / ancien.relative_to(_agent()))
            deplacer(p, cible)
    except OSError as exc:
        for de, vers in reversed(faits):
            de.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(vers), str(de))
        (_depot() / "pret.json").unlink(missing_ok=True)
        r = {"fait": False, "le": time.time(), "detail": f"La reprise a échoué, tout a été remis comme avant : {exc}"}
        copie._poser(_depot() / "derniere.json", r)
        return r
    annuler()
    r = {"fait": True, "le": time.time(), "conversations": pret.get("conversations", 0), "ecart": str(ecart) if ecart.exists() else ""}
    copie._poser(_depot() / "derniere.json", r)
    return r


# ── Ce que l'écran suit ────────────────────────────────────────────────


def lancer(quoi: str, **avec: Any) -> dict[str, Any]:
    """Une seule à la fois, hors de la requête : la valise de deux ans de conversations prend une minute."""
    global _travail
    with _VERROU:
        if _travail["etat"] == "en_cours":
            raise ValiseImpossible("Une valise est déjà en cours.")
        if quoi == "faire":
            _phrase(avec.get("phrase", ""))
        _travail = {"etat": "en_cours", "quoi": quoi, "depuis": time.time()}

    def corps() -> None:
        global _travail
        try:
            r = faire(avec["phrase"]) if quoi == "faire" else preparer(avec["fichier"], avec["phrase"])
            _travail = {"etat": "fait", "quoi": quoi, **r}
        except Exception as exc:  # noqa: BLE001 - dit à l'écran, le fil n'a personne d'autre à qui le dire
            if not isinstance(exc, ValiseImpossible):
                logger.warning("valise impossible", exc_info=True)
            _travail = {"etat": "echec", "quoi": quoi, "erreur": str(exc) or type(exc).__name__}

    threading.Thread(target=corps, name="valise", daemon=True).start()
    return lire()


def lire() -> dict[str, Any]:
    return {"travail": dict(_travail), "attente": en_attente(), "derniere": copie._json(_depot() / "derniere.json") or None,
            "trouvees": trouvees(), "sortie": str(dossier_de_sortie())}


__all__ = ["ValiseImpossible", "annuler", "appliquer", "contenu", "faire", "lancer", "lire", "preparer", "trouvees"]
