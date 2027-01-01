"""La copie hebdomadaire de l'état de Hermes OS sur un autre disque, et l'essai mensuel de restauration (audit C9).

Remplace le script personnel de l'opérateur, dont les copies pesaient 14 et 19 Go : moteurs de voix, contextes du moteur,
copies de l'agent, et 189 bases SQLite venues de projets d'essai. Une copie en clair sert à revenir vite ; une copie
chiffrée, sur un autre disque encore, peut quitter la maison.

**Une copie jamais relue n'est pas une sauvegarde.** Du 15 novembre au 13 décembre 2026, toutes ont échoué sans qu'un écran
le dise. Chaque mois, la dernière copie est donc déchiffrée et décompressée en entier dans un dossier temporaire ; ses
bases sont ouvertes, contrôlées, et leur nombre de lignes comparé à celui relevé le jour de la copie.

Lancé par `hermes-os-sauvegarde.timer`, hors du backend : une sauvegarde doit se faire même quand Hermes OS est arrêté."""
from __future__ import annotations

import fnmatch
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO, Callable, ContextManager, Iterator, Optional
from urllib.parse import quote

from backend.core import etat
from backend.sauvegardes import chiffre
from backend.stockage.disques import autres_disques

logger = logging.getLogger("hermes_os.sauvegardes")

#: Ce que la copie écarte, et pourquoi. Tout le reste est pris : un dossier nouveau est sauvé sans qu'on y pense.
ECARTES = (
    ("cache", "cache"), ("qualif/cache", "cache"),
    ("llamacpp/slots", "contextes du moteur, recalculés au besoin"), ("quarantaine/slots-*", "contextes du moteur"),
    ("venvs", "environnement réinstallable"), ("*-venv", "environnement réinstallable"), ("qualif/envs", "environnement réinstallable"),
    # Sous Windows, tout vit au même endroit : sans ces lignes, la copie emportait 30 Go de modèles.
    ("studio/ComfyUI*", "moteur et modèles du Studio, réinstallables"), ("studio/telechargements", "téléchargements du Studio"),
    ("modeles", "modèles téléchargeables"), ("llama.cpp", "moteur réinstallable"), ("fenetre", "profil de la fenêtre de Hermes OS"),
    ("voix/moteurs", "moteurs de voix, réinstallables depuis l'écran"), ("bench-models", "modèles téléchargeables"),
    ("tau2-bench", "dépôt d'un banc d'essai"), ("banc-factory", "projets d'essai"), ("essais-factory", "projets d'essai"),
    ("checkpoints", "points de reprise : des copies de projets, pour annuler une mission sur place"),
    ("jarvis/navigateur-*", "profil du navigateur de Hermes"),
    ("sauvegardes", "copies d'avant mise à jour"), ("agent/sauvegardes", "copies d'avant mise à jour"),
    ("versions", "versions publiées, refaites depuis le dépôt"),
    ("points-de-retour", "copies d'avant mise à jour"), ("backups", "copies d'avant mise à jour"),
)
#: Une seule, demandé par l'opérateur le 2026-12-23 pour ne pas remplir ses disques. L'ancienne n'est retirée qu'une
#: fois la nouvelle entièrement écrite.
GARDEES = 1
ESSAI_TOUS_LES_S = 28 * 86400.0
_BASES = (".db", ".sqlite3")
_ANNEXES = tuple(b + s for b in _BASES for s in ("-wal", "-shm", "-journal"))
# zstd est dans la bibliothèque standard à partir de Python 3.14.
_COMPRESSION = "zst" if sys.version_info >= (3, 14) else "gz"
_DATEE = re.compile(r"^hermes-os-\d{4}-\d{2}-\d{2}\.tar\.")


class SauvegardeImpossible(RuntimeError):
    """Dit à l'opérateur tel quel."""


# ── Réglages et résultats ──────────────────────────────────────────────

def _json(chemin: Path) -> dict[str, Any]:
    try:
        d = json.loads(chemin.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _poser(chemin: Path, d: dict[str, Any]) -> None:
    tampon = chemin.with_suffix(".tmp")
    tampon.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tampon.replace(chemin)


def reglages() -> dict[str, Any]:
    d = _json(etat.chemin("config", "sauvegardes.json"))
    return {"disque": str(d.get("disque") or ""), "disque_chiffre": str(d.get("disque_chiffre") or ""),
            "dossiers": [str(x) for x in d.get("dossiers") or []]}


def regler(disque: str, disque_chiffre: str, dossiers: list[str]) -> dict[str, Any]:
    branches = [d["point"] for d in autres_disques(etat.racine())]
    for point in filter(None, (disque, disque_chiffre)):
        if point not in branches:
            raise SauvegardeImpossible(f"« {point} » n'est pas un autre disque branché et inscriptible.")
    propres = []
    for d in filter(None, (x.strip() for x in dossiers)):
        p = Path(d).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise SauvegardeImpossible(f"« {d} » n'est pas un dossier de cette machine.")
        propres.append(str(p))
    if disque_chiffre:
        chiffre.creer_la_cle()
    _poser(etat.chemin("config", "sauvegardes.json"), {"disque": disque, "disque_chiffre": disque_chiffre, "dossiers": propres})
    return reglages()


def resultats() -> dict[str, Any]:
    return _json(etat.chemin("logs", "sauvegardes.json"))


def _noter(**quoi: Any) -> None:
    _poser(etat.chemin("logs", "sauvegardes.json"), {**resultats(), **quoi})


# ── Ce qui part ────────────────────────────────────────────────────────

def raison_d_ecart(relatif: str) -> str:
    return next((raison for motif, raison in ECARTES if fnmatch.fnmatchcase(relatif, motif)), "")


def _taille(dossier: str) -> int:
    """`scandir` rend la taille avec le nom : fichier par fichier, le ComfyUI du Studio (70 000) demandait plus de vingt secondes."""
    total = 0
    try:
        with os.scandir(dossier) as entrees:
            for e in entrees:
                try:
                    total += _taille(e.path) if e.is_dir(follow_symlinks=False) else e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def _fichiers(racine: Path) -> Iterator[str]:
    """Les fichiers à copier, relatifs à la racine d'état ; un dossier écarté n'est même pas parcouru."""
    for dossier, sous, noms in os.walk(racine):
        rel = os.path.relpath(dossier, racine).replace(os.sep, "/")
        prefixe = "" if rel == "." else rel + "/"
        sous[:] = sorted(s for s in sous if not raison_d_ecart(prefixe + s))
        yield from (prefixe + n for n in sorted(noms))


def estimer(racine: Optional[Path] = None) -> dict[str, Any]:
    """Ce que la copie prendrait, avant compression. Lecture seule."""
    racine = racine or etat.racine()
    garde, bases = 0, 0
    for rel in _fichiers(racine):
        try:
            garde += (racine / rel).lstat().st_size
        except OSError:
            continue
        bases += rel.endswith(_BASES)
    ecartes = []
    for dossier, sous, _ in os.walk(racine):
        rel = os.path.relpath(dossier, racine).replace(os.sep, "/")
        prefixe = "" if rel == "." else rel + "/"
        for s in [s for s in sous if raison_d_ecart(prefixe + s)]:
            sous.remove(s)
            octets = _taille(os.path.join(dossier, s))
            if octets:
                ecartes.append({"chemin": prefixe + s, "octets": octets, "raison": raison_d_ecart(prefixe + s)})
    return {"octets": garde, "bases": bases, "ecartes": sorted(ecartes, key=lambda e: -e["octets"])}


# ── Bases SQLite ───────────────────────────────────────────────────────

def _lignes(base: Path) -> int:
    """Le nombre de lignes de toutes les tables ordinaires. Une table virtuelle demande son extension : elle est sautée."""
    with closing(sqlite3.connect(f"file:{quote(str(base))}?mode=ro", uri=True)) as c:
        tables = [n for n, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")
                  if not str(sql or "").upper().startswith("CREATE VIRTUAL")]
        return sum(c.execute(f'SELECT count(*) FROM "{t.replace(chr(34), chr(34) * 2)}"').fetchone()[0] for t in tables)


def _copier_base(source: Path, cible: Path) -> int:
    """Une copie cohérente pendant que le backend écrit, ce qu'une copie de fichier ne garantit pas."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    depuis = sqlite3.connect(f"file:{quote(str(source))}?mode=ro", uri=True, timeout=60)
    vers = sqlite3.connect(cible)
    try:
        depuis.backup(vers)
        if vers.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("copie abîmée")
    finally:
        vers.close()
        depuis.close()
    return _lignes(cible)


# ── L'archive ──────────────────────────────────────────────────────────

@contextmanager
def _lecture() -> Iterator[None]:
    """Ce qui ne se lit pas est noté à part et n'arrête pas la copie. Sous Windows, un lien posé par Docker dans un projet
    (`venv/bin/python`) passe pour un fichier ordinaire et ne s'ouvre pas : erreur 22, et aucune sauvegarde ne se faisait
    (2026-12-29). La lecture seule est couverte : un disque de sauvegarde plein ou débranché doit toujours arrêter la copie."""
    try:
        yield
    except (FileNotFoundError, PermissionError):
        raise
    except OSError as exc:
        raise PermissionError(exc.errno, str(exc)) from exc


def _ajouter(t: tarfile.TarFile, source: Path, nom: str) -> int:
    """Un fichier de moins de 64 Mio est lu avant d'écrire son en-tête : un journal raccourci pendant la copie laisserait
    sinon une taille annoncée fausse, et toute la suite de l'archive serait illisible."""
    with _lecture():
        info = t.gettarinfo(str(source), nom)
    if info is None:
        return 0
    if not info.isfile():
        t.addfile(info)
        return 0
    with _lecture():
        f = open(source, "rb")
    with f:
        contenu: BinaryIO = f
        if info.size < 64 * 1024 ** 2:
            with _lecture():
                lu = f.read()
            info.size, contenu = len(lu), io.BytesIO(lu)
        t.addfile(info, contenu)
    return 1


def _archiver(sortie: BinaryIO, dossiers: list[str]) -> dict[str, Any]:
    racine = etat.racine()
    bases: dict[str, int] = {}
    ratees: list[str] = []
    fichiers = 0
    with tempfile.TemporaryDirectory(dir=etat.chemin("cache", "x").parent, prefix="copie-") as tmp:
        retenus = list(_fichiers(racine))
        for rel in [r for r in retenus if r.endswith(_BASES) and not (racine / r).is_symlink()]:
            try:
                bases[rel] = _copier_base(racine / rel, Path(tmp) / rel)
            except sqlite3.Error as exc:
                # Copiée telle quelle plutôt que perdue ; une seule base illisible a bloqué un mois de sauvegardes.
                logger.warning("base %s copiée telle quelle : %s", rel, exc)
                (Path(tmp) / rel).unlink(missing_ok=True)
                ratees.append(rel)
        with tarfile.open(fileobj=sortie, mode=f"w|{_COMPRESSION}") as t:  # type: ignore[call-overload]
            entete = json.dumps({"le": time.time(), "bases": bases, "ratees": ratees}, ensure_ascii=False).encode()
            info = tarfile.TarInfo("manifeste.json")
            info.size, info.mtime = len(entete), int(time.time())
            t.addfile(info, io.BytesIO(entete))
            entrees = [(Path(tmp) / rel if rel in bases else racine / rel, f"hermes-os/{rel}")
                       for rel in retenus if not rel.endswith(_ANNEXES)]
            entrees += [(Path(base) / f, f"dossiers/{Path(d).name}/{(Path(base) / f).relative_to(d)}")
                        for d in dossiers for base, _, fs in os.walk(d) for f in fs]
            for source, nom in entrees:
                try:
                    fichiers += _ajouter(t, source, nom)
                except FileNotFoundError:
                    continue  # effacé depuis le relevé : l'état vit pendant la copie
                except PermissionError:
                    ratees.append(nom)
    return {"bases": len(bases), "lignes": sum(bases.values()), "ratees": ratees, "fichiers": fichiers}


def _place(point: str, sous: str) -> Path:
    if point not in [d["point"] for d in autres_disques(etat.racine())]:
        # Sans ce contrôle, un disque débranché ferait écrire la copie sur le disque système, sous le point de montage vide.
        raise SauvegardeImpossible(f"Le disque {point} n'est pas branché.")
    d = Path(point) / "Sauvegardes" / sous
    d.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(d).free < estimer()["octets"]:
        raise SauvegardeImpossible(f"Il n'y a pas assez de place sur {point}.")
    return d


def _finir(partiel: Path, final: Path) -> None:
    with open(partiel, "rb+") as f:
        os.fsync(f.fileno())
    os.replace(partiel, final)
    # Seuls les fichiers datés que cette fonction écrit : le dossier peut contenir autre chose.
    for ancien in sorted(p for p in final.parent.iterdir() if _DATEE.match(p.name) and not p.name.endswith(".partiel"))[:-GARDEES]:
        ancien.unlink()


def sauvegarder() -> dict[str, Any]:
    """Les deux copies. L'échec de l'une n'empêche pas l'autre ; chacun se lit dans la Garde."""
    r = reglages()
    if not (r["disque"] or r["disque_chiffre"]):
        raise SauvegardeImpossible("Aucun disque n'est choisi. Choisis-le dans la Garde, Services et machine, Sauvegardes.")
    nom = f"hermes-os-{date.today().isoformat()}.tar.{_COMPRESSION}"
    copie: Optional[Path] = None

    def claire() -> dict[str, Any]:
        nonlocal copie
        final = _place(r["disque"], "hermes-os") / nom
        partiel = final.with_name(final.name + ".partiel")
        with open(partiel, "wb") as f:
            bilan = _archiver(f, r["dossiers"])
        _finir(partiel, final)
        copie = final
        return {**bilan, "fichier": str(final)}

    def chiffree() -> dict[str, Any]:
        final = _place(r["disque_chiffre"], "hermes-os-chiffre") / (nom + chiffre.extension())
        partiel = final.with_name(final.name + ".partiel")
        with chiffre.chiffrer(partiel) as sortie:
            if copie is not None:
                with open(copie, "rb") as f:
                    shutil.copyfileobj(f, sortie, 1024 ** 2)
                bilan = {k: resultats()["copie"][k] for k in ("bases", "lignes", "ratees", "fichiers")}
            else:
                bilan = _archiver(sortie, r["dossiers"])
        _finir(partiel, final)
        return {**bilan, "fichier": str(final)}

    for genre, point, faire in (("copie", r["disque"], claire), ("chiffree", r["disque_chiffre"], chiffree)):
        if not point:
            continue
        debut = time.time()
        try:
            bilan = faire()
            _noter(**{genre: {**bilan, "le": debut, "duree_s": round(time.time() - debut), "octets": os.path.getsize(bilan["fichier"])},
                      f"echec_{genre}": None})
        except Exception as exc:  # noqa: BLE001 - noté pour l'écran, et la seconde copie se fait quand même
            logger.exception("sauvegarde « %s » en échec", genre)
            _noter(**{f"echec_{genre}": {"le": debut, "raison": str(exc)[:300]}})
    return resultats()


# ── L'essai de restauration ────────────────────────────────────────────

def essai_du() -> bool:
    e = resultats().get("essai") or {}
    return not e.get("fait") or time.time() - float(e.get("le") or 0) > ESSAI_TOUS_LES_S


def tester_la_restauration() -> dict[str, Any]:
    """La copie chiffrée d'abord : elle prouve aussi que la clé l'ouvre."""
    r = resultats()
    fichier = next((Path(c["fichier"]) for c in (r.get("chiffree"), r.get("copie")) if c and Path(c["fichier"]).is_file()), None)
    debut = time.time()
    try:
        if fichier is None:
            raise SauvegardeImpossible("Aucune copie n'est lisible : le disque est peut-être débranché.")
        bilan = {"fait": True, "detail": "", **_restaurer_a_part(fichier)}
    except Exception as exc:  # noqa: BLE001 - un essai raté est un résultat, le plus utile de tous
        logger.exception("essai de restauration en échec")
        bilan = {"fait": False, "detail": str(exc)[:300]}
    bilan |= {"le": debut, "duree_s": round(time.time() - debut), "fichier": str(fichier or "")}
    _noter(essai=bilan)
    return bilan


def _restaurer_a_part(fichier: Path) -> dict[str, Any]:
    ouvrir: Callable[[], ContextManager[BinaryIO]] = (lambda: chiffre.dechiffrer(fichier)) if fichier.suffix in (".gpg", ".hos") \
        else (lambda: open(fichier, "rb"))
    attendues: dict[str, int] = {}
    fichiers = 0
    with tempfile.TemporaryDirectory(dir=etat.chemin("cache", "x").parent, prefix="restauration-") as tmp:
        with ouvrir() as flux, tarfile.open(fileobj=flux, mode="r|" + ("gz" if ".tar.gz" in fichier.name else "zst")) as t:  # type: ignore[call-overload]
            for m in t:
                if m.name == "manifeste.json":
                    attendues = json.loads(t.extractfile(m).read())["bases"]  # type: ignore[union-attr]
                    continue
                fichiers += m.isfile()
                if m.name.removeprefix("hermes-os/") in attendues:
                    t.extract(m, tmp, filter="data")
        if not attendues:
            raise SauvegardeImpossible("La copie ne contient aucune base.")
        for rel, lignes in attendues.items():
            base = Path(tmp) / "hermes-os" / rel
            if not base.is_file():
                raise SauvegardeImpossible(f"La base {rel} manque dans la copie.")
            with closing(sqlite3.connect(f"file:{quote(str(base))}?mode=ro", uri=True)) as c:
                if (verdict := c.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
                    raise SauvegardeImpossible(f"La base {rel} est abîmée : {verdict}")
            if (lues := _lignes(base)) != lignes:
                raise SauvegardeImpossible(f"La base {rel} rend {lues} lignes au lieu de {lignes}.")
    return {"bases": len(attendues), "lignes": sum(attendues.values()), "fichiers": fichiers}
