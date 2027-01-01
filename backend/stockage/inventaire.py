"""Ce qui prend la place sur le disque : modèles et gros dossiers, leur rôle, leur dernière utilisation (audit C8).

Le relevé parcourt des centaines de gigaoctets de fichiers : il tourne dans un fil à part et se garde en cache. L'écran
lit le cache ; seuls les rôles, les traces d'utilisation et les fichiers ouverts, rapides à lire, sont recalculés.

**La dernière utilisation ne s'invente pas.** Elle vient du registre des exécutions, des tours du chat ou des rendus du
Studio. À défaut, la date d'accès du fichier, mais seulement si le disque l'enregistre : ce SSD est monté en `noatime`,
et sa date d'accès n'est que celle de la copie. Un modèle servi hier y passerait pour inutilisé depuis des mois."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.core import etat

logger = logging.getLogger("hermes_os.stockage")

MODELE_MIN = 200 * 1024 ** 2
DOSSIER_MIN = 1024 ** 3
PROFONDEUR = 3
RELEVE_VALABLE_S = 24 * 3600.0
EXTENSIONS = (".gguf", ".safetensors", ".strata", ".ckpt", ".pt", ".pth", ".onnx", ".bin", ".sft")
_FRAGMENT = re.compile(r"-\d{5}-of-(\d{5})(?=\.[a-z]+$)", re.I)

#: `model.safetensors` existe en dix exemplaires : seul son dossier le distingue, à l'écran comme dans la recherche.
_PASSE_PARTOUT = re.compile(r"^(model|pytorch_model|diffusion_pytorch_model|transformer|weights|dense)[-.\w]*$", re.I)

_verrou = threading.Lock()
_fil: Optional[threading.Thread] = None


# ── Où regarder ────────────────────────────────────────────────────────

def _strata() -> Path:
    return Path(os.environ.get("HERMES_OS_STRATA") or Path.home() / ".local/share/hermes-os-strata")


def racines_des_modeles() -> list[Path]:
    """Les dossiers où l'assistant peut proposer un geste. L'état de Hermes OS n'y est pas : on ne fait que le mesurer."""
    from backend.capabilities.registry import _dossier_modeles
    from backend.core.config import get_settings
    from backend.studio import emplacements

    comfy = emplacements.modeles_comfy()
    voulues = [_dossier_modeles().parent, Path(get_settings().llamacpp_gguf_dir), _strata(),
               *([Path(comfy).parent] if comfy else [])]
    racines: list[Path] = []
    for r in sorted({v.expanduser().resolve() for v in voulues}, key=lambda p: len(p.parts)):
        if r.is_dir() and r != Path.home() and not any(r.is_relative_to(x) for x in racines):
            racines.append(r)
    return racines


# ── Le relevé, en tâche de fond ────────────────────────────────────────

def _entrees(dossier: str) -> Iterator[os.DirEntry]:
    try:
        with os.scandir(dossier) as d:
            yield from d
    except OSError:
        return


def _parcourir(racine: Path) -> tuple[list[dict[str, Any]], dict[tuple[str, ...], int]]:
    """Les gros modèles, et le poids du reste cumulé par dossier jusqu'à `PROFONDEUR`. Aucun lien n'est suivi."""
    modeles: list[dict[str, Any]] = []
    poids: dict[tuple[str, ...], int] = {}
    paquets = _strata() / "packs"
    pile: list[tuple[str, tuple[str, ...]]] = [(str(racine), ())]
    while pile:
        dossier, parties = pile.pop()
        for e in _entrees(dossier):
            try:
                if e.is_symlink():
                    cible = os.path.realpath(e.path)
                    if e.name.lower().endswith(EXTENSIONS) and os.path.isfile(cible) and os.path.getsize(cible) >= MODELE_MIN:
                        modeles.append({"chemin": e.path, "octets": os.path.getsize(cible), "ailleurs": cible,
                                        "modifie": os.path.getmtime(cible), "acces": 0.0})
                    continue
                if e.is_dir():
                    pile.append((e.path, parties + (e.name,)))
                    continue
                s = e.stat()
            except OSError:
                continue
            if s.st_size >= MODELE_MIN and e.name.lower().endswith(EXTENSIONS) and Path(dossier) != paquets \
                    and not Path(dossier).is_relative_to(paquets):
                modeles.append({"chemin": e.path, "octets": s.st_size, "ailleurs": "", "modifie": s.st_mtime, "acces": s.st_atime})
                continue
            for n in range(min(len(parties), PROFONDEUR) + 1):
                poids[parties[:n]] = poids.get(parties[:n], 0) + s.st_size
    return modeles, poids


def _gros_dossiers(racine: Path, poids: dict[tuple[str, ...], int]) -> list[dict[str, Any]]:
    """Le dossier le plus précis qui explique la place : `depthflow/.venv` plutôt que `depthflow`, jamais les deux."""
    sortie = []

    def visiter(p: tuple[str, ...]) -> None:
        chemin = racine.joinpath(*p)
        enfants = [] if (chemin / "pyvenv.cfg").exists() or chemin.name == ".git" else \
            [e for e, o in poids.items() if len(e) == len(p) + 1 and e[:len(p)] == p and o >= DOSSIER_MIN]
        for e in enfants:
            visiter(e)
        reste = poids[p] - sum(poids[e] for e in enfants)
        if reste >= DOSSIER_MIN and p:
            sortie.append({"chemin": str(chemin), "octets": reste, "partiel": bool(enfants), "modifie": chemin.stat().st_mtime})

    if () in poids:
        visiter(())
    return sortie


def _regrouper(modeles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Un GGUF découpé en fragments est un seul modèle : en déplacer un sur deux le casserait."""
    groupes: dict[str, list[dict[str, Any]]] = {}
    for m in modeles:
        groupes.setdefault(_FRAGMENT.sub("", m["chemin"]), []).append(m)
    return [{**max(g, key=lambda m: m["modifie"]), "chemin": sorted(x["chemin"] for x in g)[0],
             "octets": sum(x["octets"] for x in g), "fichiers": sorted(x["chemin"] for x in g)} for g in groupes.values()]


def relever() -> dict[str, Any]:
    debut = time.monotonic()
    elements: list[dict[str, Any]] = []
    racines = racines_des_modeles()
    for racine in [*racines, etat.racine()]:
        gestes = racine in racines
        modeles, poids = _parcourir(racine)
        elements += [{**m, "genre": "modele", "gestes": gestes} for m in _regrouper(modeles)]
        elements += [{**d, "genre": "modele" if Path(d["chemin"]).parent == _strata() / "packs" else "dossier",
                      "fichiers": [d["chemin"]], "ailleurs": "", "acces": 0.0, "gestes": gestes}
                     for d in _gros_dossiers(racine, poids)]
    releve = {"le": time.time(), "duree_s": round(time.monotonic() - debut, 1), "elements": elements}
    cible = _cache()
    tampon = cible.with_suffix(".tmp")
    tampon.write_text(json.dumps(releve), encoding="utf-8")
    tampon.replace(cible)
    return releve


def _cache() -> Path:
    return etat.chemin("cache", "stockage.json")


def dernier_releve() -> Optional[dict[str, Any]]:
    try:
        return json.loads(_cache().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def relever_en_fond() -> bool:
    """Faux si un relevé tourne déjà."""
    global _fil

    def travail() -> None:
        try:
            relever()
        except Exception:  # noqa: BLE001 - le relevé précédent reste affiché
            logger.exception("relevé du stockage en échec")

    with _verrou:
        if _fil is not None and _fil.is_alive():
            return False
        _fil = threading.Thread(target=travail, name="stockage-releve", daemon=True)
        _fil.start()
        return True


def releve_en_cours() -> bool:
    return _fil is not None and _fil.is_alive()


def nom_de(e: dict[str, Any]) -> str:
    p = Path(_FRAGMENT.sub("", e["chemin"]))
    if e["genre"] == "dossier" or _PASSE_PARTOUT.match(p.name):
        return f"{p.parent.name}/{p.name}"
    return p.name


# ── À quoi ça sert, et quand ça a servi ────────────────────────────────

def _fichiers_par_etiquette() -> dict[str, list[str]]:
    from backend.runtime.llamacpp_catalog import list_catalog_tags, resolve_profile

    sortie: dict[str, list[str]] = {}
    for tag in list_catalog_tags():
        try:
            p = resolve_profile(tag, None)
        except Exception:  # noqa: BLE001 - une entrée cassée n'empêche pas de lire les autres
            logger.debug("profil %s illisible", tag, exc_info=True)
            continue
        sortie[tag] = [os.path.realpath(x) for x in (p.model_path, p.mmproj_path, p.brouillon_path) if x]
    return sortie


def _roles_par_etiquette() -> dict[str, list[str]]:
    """Les rôles du cockpit, plus les deux services qui nomment leur modèle eux-mêmes : Jarvis et la réécriture du Studio."""
    import yaml

    from backend.core.config import load_models_config
    from backend.studio.consigne import REECRIVAIN

    sortie: dict[str, list[str]] = {}
    for role, spec in ((load_models_config() or {}).get("roles") or {}).items():
        sortie.setdefault(str((spec or {}).get("model") or ""), []).append(role)

    def chercher(v: Any) -> Iterator[str]:
        if isinstance(v, dict):
            for k, x in v.items():
                yield from ([x] if k == "modele" and isinstance(x, str) else chercher(x))
        elif isinstance(v, list):
            for x in v:
                yield from chercher(x)

    try:
        jarvis = yaml.safe_load((etat.RACINE_DEPOT / "config" / "jarvis.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        jarvis = None
    for tag in set(chercher(jarvis)):
        sortie.setdefault(tag, []).append("jarvis")
    sortie.setdefault(REECRIVAIN, []).append("studio_reecriture")
    return sortie


def _dates_par_etiquette() -> dict[str, tuple[float, str]]:
    """Dernière exécution ou dernier tour de chat de chaque modèle."""
    from sqlalchemy import func, select

    from backend.conversation.tours import TourRow, _session_db
    from backend.runs.registre import Registre

    def horodatage(v: Any) -> float:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()

    dates: dict[str, tuple[float, str]] = {}
    try:
        for modele, le in Registre().derniers_par_modele():
            dates[modele] = (horodatage(le), "executions")
    except Exception:  # noqa: BLE001
        logger.warning("registre des exécutions illisible pour le stockage", exc_info=True)
    try:
        with _session_db() as s:
            for modele, le in s.execute(select(TourRow.modele, func.max(TourRow.debut)).group_by(TourRow.modele)):
                if le and (t := horodatage(le)) > dates.get(modele, (0.0, ""))[0]:
                    dates[modele] = (t, "chat")
    except Exception:  # noqa: BLE001
        logger.warning("tours du chat illisibles pour le stockage", exc_info=True)
    return dates


def _studio() -> tuple[dict[str, list[str]], dict[str, float]]:
    """Par nom de fichier : les traitements du Studio qui le chargent, et la date du dernier rendu qui l'a employé."""
    from backend.studio import rendus, workflows

    traitements: dict[str, list[str]] = {}
    requis: dict[str, set[str]] = {}
    for nom in workflows.lister():
        fichiers = {os.path.basename(f) for f in workflows.fichiers_requis(workflows._charger(nom))}
        requis[nom] = fichiers
        for f in fichiers:
            traitements.setdefault(f, []).append((workflows.DESCRIPTIONS.get(nom) or {}).get("titre") or nom)
    dates: dict[str, float] = {}
    for r in rendus.lire():
        choisis = {os.path.basename(v) for v in (r.get("parametres") or {}).values()
                   if isinstance(v, str) and v.lower().endswith(EXTENSIONS)}
        for f in requis.get(str(r.get("workflow") or ""), set()) | choisis:
            dates[f] = max(dates.get(f, 0.0), float(r.get("le") or 0.0))
    return traitements, dates


def _textes_du_projet() -> dict[str, str]:
    """Le code et la configuration qui peuvent nommer un modèle ; ni les tests ni les documents, qui citent aussi les morts."""
    textes: dict[str, str] = {}
    for base in ("backend", "config", "packaging", "scripts"):
        for dossier, sous, fichiers in os.walk(etat.RACINE_DEPOT / base):
            sous[:] = [s for s in sous if s not in ("tests", "__pycache__", "node_modules")]
            for f in fichiers:
                p = Path(dossier) / f
                try:
                    if p.stat().st_size < 1_500_000:
                        textes[str(p.relative_to(etat.RACINE_DEPOT))] = p.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
    return textes


def _acces_enregistre(chemin: str) -> bool:
    import psutil

    portes = [p for p in psutil.disk_partitions(all=False)
              if chemin == p.mountpoint or chemin.startswith(p.mountpoint.rstrip("/") + "/")]
    return bool(portes) and "noatime" not in max(portes, key=lambda p: len(p.mountpoint)).opts.split(",")


def _sans_echec(lire: Any, defaut: Any) -> Any:
    try:
        return lire()
    except Exception:  # noqa: BLE001 - une source illisible ne cache pas les tailles
        logger.warning("stockage : %s illisible", lire.__name__, exc_info=True)
        return defaut


def fichiers_ouverts() -> set[str]:
    """Les chemins qu'un programme tient ouverts ou projetés en mémoire (35 ms pour 165 processus)."""
    ouverts: set[str] = set()
    for pid in filter(str.isdigit, os.listdir("/proc") if os.path.isdir("/proc") else []):
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    ouverts.add(os.readlink(f"/proc/{pid}/fd/{fd}"))
                except OSError:
                    continue
            with open(f"/proc/{pid}/maps", encoding="utf-8", errors="replace") as f:
                ouverts |= {ligne[i:].rstrip() for ligne in f if (i := ligne.find("/")) > 0}
        except OSError:
            continue
    return ouverts


def detailler(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chaque élément avec son rôle, sa dernière utilisation et ce qui le cite."""
    fichiers_de = _sans_echec(_fichiers_par_etiquette, {})
    roles_de = _sans_echec(_roles_par_etiquette, {})
    dates_de = _sans_echec(_dates_par_etiquette, {})
    traitements, rendus = _sans_echec(_studio, ({}, {}))
    textes = _sans_echec(_textes_du_projet, {})
    sortie = []
    for e in elements:
        chemins = e["fichiers"]
        reels = [os.path.realpath(c) for c in chemins]
        tags = [t for t, fs in fichiers_de.items() if any(f == r or f.startswith(r + os.sep) for f in fs for r in reels)]
        noms = [os.path.basename(c) for c in chemins]
        nom = nom_de(e)
        aiguilles = [nom] if "/" in nom else noms
        traces = [dates_de[t] for t in tags if t in dates_de] + [(rendus[n], "rendus") for n in noms if rendus.get(n)]
        quand, source = max(traces, default=(None, ""))
        if quand is None and e["acces"] and _acces_enregistre(reels[0]):
            quand, source = e["acces"], "acces"
        sortie.append({**e, "nom": nom, "etiquettes": tags,
                       "roles": sorted({r for t in tags for r in roles_de.get(t, [])}),
                       "traitements": sorted({x for n in noms for x in traitements.get(n, [])}),
                       "cite_par": sorted(f for f, t in textes.items() if any(a in t for a in aiguilles))[:6],
                       "utilise_le": quand, "utilise_source": source})
    return sorted(sortie, key=lambda x: -x["octets"])
