"""Déplacer un modèle sur un autre disque, ou le mettre à la corbeille (audit C8).

Trois accords avant de toucher un fichier : son nom recopié à l'écran, l'absence de rôle et d'usage en cours, et la
décision d'Aegis (`file_move`, `file_delete`), que la Garde demande toujours à un humain. L'accord donné, Hermes OS refait
lui-même la demande identique, comme pour les routines : l'opérateur n'a pas à revenir cliquer dans l'Arsenal.

Déplacer, c'est copier, relire la copie depuis le disque, comparer les sommes de contrôle, puis poser un lien à la place de
l'original en un seul renommage. À aucun moment le fichier n'existe nulle part."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional

from backend.stockage import inventaire
from backend.stockage.disques import autres_disques

logger = logging.getLogger("hermes_os.stockage")

#: Aegis reconnaît ce demandeur : lui seul peut demander un geste dans les dossiers de modèles, hors de `ALLOWED_PATHS`.
DEMANDEUR = "hermes-os.stockage"
ACTIONS = {"deplacer": "file_move", "jeter": "file_delete"}
BLOC = 8 * 1024 ** 2

_verrou = threading.Lock()
_courant: Optional[dict[str, Any]] = None
_derniers: deque[dict[str, Any]] = deque(maxlen=10)


class GesteRefuse(RuntimeError):
    """Dit à l'opérateur tel quel."""


# ── Ce qui interdit un geste ───────────────────────────────────────────

def refus(e: dict[str, Any], geste: str, ouverts: set[str], studio_actif: bool = False) -> str:
    """Pourquoi ce geste est impossible sur cet élément, ou « »."""
    if not e["gestes"]:
        return "Ce dossier appartient à Hermes OS : l'assistant le mesure, sans y toucher."
    if e["ailleurs"]:
        return "Ce modèle est déjà sur un autre disque."
    if geste == "deplacer" and (e["genre"] == "dossier" or any(os.path.isdir(f) for f in e["fichiers"])):
        return "Un dossier ne se déplace pas : ses droits et ses liens se perdraient sur l'autre disque."
    if e["roles"]:
        return "Ce modèle a un rôle. Donne d'abord ce rôle à un autre modèle."
    reels = [os.path.realpath(f) for f in e["fichiers"]]
    if any(o == r or o.startswith(r + os.sep) for o in ouverts for r in reels):
        return "Un programme s'en sert en ce moment."
    if studio_actif and e["traitements"]:
        return "La file du Studio tourne et un de ses traitements charge ce fichier."
    if e["genre"] == "dossier" and e.get("partiel"):
        return "Ce dossier contient d'autres éléments de cette liste : occupe-toi d'eux d'abord."
    if e["genre"] == "dossier" and e["cite_par"]:
        return f"Hermes OS s'en sert : {e['cite_par'][0]} le nomme."
    return ""


def _studio_actif() -> bool:
    from backend.studio import routes

    return routes._nuit is not None and routes._nuit.is_alive()


def vue() -> dict[str, Any]:
    """L'écran : le dernier relevé, enrichi, et l'état des gestes. Relance un relevé périmé, sans l'attendre."""
    releve = inventaire.dernier_releve()
    if releve is None or time.time() - releve["le"] > inventaire.RELEVE_VALABLE_S:
        inventaire.relever_en_fond()
    ouverts, studio = inventaire.fichiers_ouverts(), _studio_actif()
    elements = inventaire.detailler([e for e in (releve or {}).get("elements", []) if os.path.lexists(e["chemin"])])
    racines = inventaire.racines_des_modeles()
    disque = shutil.disk_usage(racines[0]) if racines else None
    return {
        "releve_le": releve and releve["le"], "releve_en_cours": inventaire.releve_en_cours(),
        "disque": disque and {"libre": disque.free, "total": disque.total},
        "destinations": autres_disques(racines[0]) if racines else [],
        "elements": [{**{k: e[k] for k in ("chemin", "nom", "genre", "octets", "ailleurs", "roles", "traitements", "cite_par",
                                           "etiquettes", "utilise_le", "utilise_source")},
                      "refus": {g: refus(e, g, ouverts, studio) for g in ACTIONS}} for e in elements],
        "travail": _courant, "derniers": list(_derniers),
    }


# ── Demander ───────────────────────────────────────────────────────────

def _element(chemin: str) -> dict[str, Any]:
    """Seul un élément du relevé peut être visé : aucun chemin libre n'arrive de l'écran."""
    brut = next((e for e in (inventaire.dernier_releve() or {}).get("elements", []) if e["chemin"] == chemin), None)
    if brut is None or not os.path.lexists(chemin):
        raise GesteRefuse("Cet élément n'est plus dans le relevé. Refais le relevé.")
    return inventaire.detailler([brut])[0]


def _destination(e: dict[str, Any], point: str) -> Path:
    if point not in [d["point"] for d in autres_disques(Path(e["chemin"]))]:
        raise GesteRefuse("Ce disque n'est pas branché, ou il n'accepte pas l'écriture.")
    racine = next(r for r in inventaire.racines_des_modeles() if Path(e["chemin"]).is_relative_to(r))
    return Path(point) / "Hermes-OS" / "modeles" / racine.name / Path(e["chemin"]).relative_to(racine).parent


def demander(chemin: str, geste: str, confirmation: str, point: str = "") -> dict[str, Any]:
    if geste not in ACTIONS:
        raise GesteRefuse("Geste inconnu.")
    e = _element(chemin)
    if confirmation.strip() != e["nom"]:
        raise GesteRefuse("Recopie le nom exact pour confirmer.")
    return _soumettre(e, geste, point)


def _aegis():
    from backend.core.agent_registry import get_agent_registry

    return get_agent_registry().get("aegis")


def _soumettre(e: dict[str, Any], geste: str, point: str) -> dict[str, Any]:
    from backend.security.aegis_engine import ActionRequest, Verdict

    raison = refus(e, geste, inventaire.fichiers_ouverts(), _studio_actif())
    if raison:
        raise GesteRefuse(raison)
    destination = _destination(e, point) if geste == "deplacer" else None
    if destination is not None and shutil.disk_usage(point).free < e["octets"] * 1.05:
        raise GesteRefuse("Il n'y a pas assez de place sur ce disque.")
    if _courant is not None:
        raise GesteRefuse("Un autre geste est en cours. Attends qu'il finisse.")
    taille = f"{e['octets'] / 1024 ** 3:.1f} Gio"
    decision = _aegis().evaluate(ActionRequest(
        action_type=ACTIONS[geste], target_path=e["chemin"], requesting_agent=DEMANDEUR,
        description=f"Déplacer « {e['nom']} » ({taille}) vers {destination}, avec un lien à sa place" if destination
        else f"Mettre « {e['nom']} » ({taille}) à la corbeille",
        discriminants=(("geste", geste), ("point", point), ("octets", str(e["octets"])))))
    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION:
        return {"statut": "approbation_requise", "detail": "La demande est dans la Garde. Accorde-la : le geste partira tout seul."}
    if decision.verdict is not Verdict.ALLOW:
        raise GesteRefuse(f"Aegis refuse : {decision.reason}")
    _lancer(e, geste, destination)
    return {"statut": "lance", "detail": "Le geste est en cours."}


def apres_accord(demande: dict[str, Any]) -> dict[str, Any]:
    """La tentative identique que l'accord attend, dans un fil à part : relire l'inventaire prend une demi-seconde, et la
    décision arrive sur la boucle du backend."""
    if demande.get("status") != "approved":
        return {"suite": "aucune"}
    threading.Thread(target=_reprendre, args=(demande,), name="stockage-accord", daemon=True).start()
    return {"suite": "stockage"}


def _reprendre(demande: dict[str, Any]) -> None:
    """Tout est revérifié : le modèle a pu recevoir un rôle entre la demande et l'accord."""
    chemin, disc = str(demande.get("target_path") or ""), json.loads(demande.get("discriminants") or "{}")
    try:
        e = _element(chemin)
        if str(e["octets"]) != disc.get("octets"):
            raise GesteRefuse("Le fichier a changé depuis la demande.")
        _soumettre(e, str(disc.get("geste")), str(disc.get("point") or ""))
    except GesteRefuse as exc:
        _derniers.appendleft({"nom": os.path.basename(chemin), "geste": disc.get("geste"), "le": time.time(),
                              "fait": False, "detail": str(exc)})


# ── Faire ──────────────────────────────────────────────────────────────

def _lancer(e: dict[str, Any], geste: str, destination: Optional[Path]) -> None:
    global _courant

    with _verrou:
        if _courant is not None:
            raise GesteRefuse("Un autre geste est en cours. Attends qu'il finisse.")
        _courant = {"nom": e["nom"], "geste": geste, "depuis": time.time(), "octets": e["octets"], "faits": 0}
    threading.Thread(target=_executer, args=(e, geste, destination), name="stockage-geste", daemon=True).start()


def _executer(e: dict[str, Any], geste: str, destination: Optional[Path]) -> None:
    global _courant

    try:
        for f in e["fichiers"]:
            deplacer(Path(f), destination / Path(f).name) if destination else jeter(Path(f))
        fait, detail = True, f"Il est maintenant dans {destination}." if destination else \
            "Il est dans la corbeille. La place ne sera rendue qu'une fois la corbeille vidée."
    except Exception as exc:  # noqa: BLE001 - l'écran dit l'échec, l'original est intact
        logger.exception("geste de stockage « %s » sur %s", geste, e["chemin"])
        fait, detail = False, str(exc)
    _derniers.appendleft({"nom": e["nom"], "geste": geste, "le": time.time(), "fait": fait, "detail": detail})
    _courant = None
    inventaire.relever_en_fond()


def _somme(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        # Sans cela, la relecture viendrait de la mémoire et ne prouverait rien de ce qui est écrit sur le disque.
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while bloc := f.read(BLOC):
            h.update(bloc)
    return h.hexdigest()


def deplacer(source: Path, cible: Path) -> None:
    if source.is_symlink() or not source.is_file():
        raise GesteRefuse(f"« {source.name} » n'est pas un fichier.")
    if cible.exists():
        raise GesteRefuse(f"Un fichier du même nom existe déjà : {cible}")
    avant = source.stat()
    cible.parent.mkdir(parents=True, exist_ok=True)
    partiel = cible.with_name(cible.name + ".partiel")
    h = hashlib.sha256()
    try:
        with open(source, "rb") as lu, open(partiel, "wb") as ecrit:
            while bloc := lu.read(BLOC):
                h.update(bloc)
                ecrit.write(bloc)
                if _courant is not None:
                    _courant["faits"] += len(bloc)
            ecrit.flush()
            os.fsync(ecrit.fileno())
        if _somme(partiel) != h.hexdigest():
            raise GesteRefuse("La copie ne correspond pas à l'original. L'original n'a pas été touché.")
        apres = source.stat()
        if (apres.st_size, apres.st_mtime_ns) != (avant.st_size, avant.st_mtime_ns):
            raise GesteRefuse("Le fichier a changé pendant la copie. L'original n'a pas été touché.")
        if os.path.realpath(source) in inventaire.fichiers_ouverts():
            raise GesteRefuse("Un programme vient d'ouvrir ce fichier. L'original n'a pas été touché.")
        os.utime(partiel, ns=(avant.st_atime_ns, avant.st_mtime_ns))
        os.replace(partiel, cible)
    except BaseException:
        partiel.unlink(missing_ok=True)
        raise
    lien = source.with_name(f".{source.name}.lien")
    lien.unlink(missing_ok=True)
    lien.symlink_to(cible)
    os.replace(lien, source)
    if source.resolve() != cible.resolve() or source.stat().st_size != avant.st_size:
        raise GesteRefuse(f"Le lien posé ne mène pas à la copie. La copie vérifiée est ici : {cible}")


def jeter(source: Path) -> None:
    gio = shutil.which("gio")
    if gio is None:
        raise GesteRefuse("La corbeille du système n'est pas disponible : la commande gio est absente.")
    r = subprocess.run([gio, "trash", "--", str(source)], capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    if r.returncode or os.path.lexists(source):
        raise GesteRefuse(f"La corbeille a refusé ce fichier : {(r.stderr or 'aucune raison donnée').strip()[:200]}")
