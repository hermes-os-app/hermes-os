"""Le centre de mises à jour du Cockpit (2026-10-16).

Vérifie au démarrage puis toutes les 24 h ce qui est publié pour Hermes OS,
Hermes Agent et llama.cpp ; applique, sur demande de l'opérateur, les mises
à jour qu'il choisit — chacune avec sa propre preuve et son propre retour
arrière (`agent.py`, `llamacpp.py`, `travailleur_hermes_os.py`).

## Jamais pendant un travail

Une mise à jour remplace le code d'un agent, le binaire qui sert les
modèles, ou redémarre le backend. Elle est refusée tant qu'un bail tient la
carte, qu'une campagne de qualification ou de catalogue tourne, ou qu'une
mission est vivante — et ces conditions sont relues avant **chaque**
composant, pas seulement au clic : la recompilation de llama.cpp dure
25 minutes.

## Un état partagé entre deux processus

La mise à jour de Hermes OS tourne hors du backend (elle le redémarre).
L'état vit donc dans un fichier, sous la racine d'état, écrit sous verrou
`flock` et remplacé atomiquement : le backend redémarré relit où en est
l'opération que son prédécesseur a lancée.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from backend.core.plateforme import deverrouiller, verrouiller
from backend.maj import composants as _c
from backend.maj.mise_a_jour import MAJ_EVENTS

logger = logging.getLogger("hermes_os.maj.centre")

INTERVALLE_PAR_DEFAUT_S = 24 * 3600
#: Le premier passage attend que le démarrage soit fini (et qu'un test qui
#: monte l'application ne déclenche jamais de requête réseau).
PREMIER_PASSAGE_S = 60
#: Le PC qui publie était éteint : l'attendre un jour entier ferait manquer le moment où il est allumé.
REESSAI_S = 3600
UNITE_HERMES_OS = "hermes-os-maj"
JOURNAL_MAX = 300
HISTORIQUE_MAX = 10

_tache: Optional[asyncio.Task] = None
_fil: Optional[threading.Thread] = None


# ── l'état sur disque ────────────────────────────────────────────────

def fichier_etat() -> Path:
    from backend.core import etat

    return etat.chemin("config", "maj", "etat.json")


@contextmanager
def _verrou() -> Iterator[dict]:
    """Lire-modifier-écrire sous verrou exclusif, entre processus."""
    f = fichier_etat()
    with open(f.with_suffix(".lock"), "a+", encoding="utf-8") as v:
        verrouiller(v)
        try:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                d = {}
            yield d
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, f)
        finally:
            deverrouiller(v)


def lire() -> dict:
    try:
        return json.loads(fichier_etat().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _publier(cle: str, charge: dict) -> None:
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(MAJ_EVENTS[cle], charge)
    except Exception:  # noqa: BLE001 — l'événement accompagne, il ne décide pas
        logger.debug("événement %s non publié", cle, exc_info=True)


# ── vérification ─────────────────────────────────────────────────────

def verifier(ids: Optional[list[str]] = None,
             verificateurs: Optional[dict[str, Callable[[], _c.EtatComposant]]] = None) -> dict:
    """Interroge les sources, garde le résultat, publie `maj.disponible`
    pour toute version **nouvellement** disponible — une notification par
    version, pas une à chaque passage."""
    verificateurs = verificateurs or _c.verificateurs()
    ids = [i for i in (ids or list(verificateurs)) if i in verificateurs]
    resultats = {i: verificateurs[i]().to_dict() for i in ids}
    nouveaux = []
    with _verrou() as d:
        v = d.setdefault("verification", {"composants": {}})
        v["composants"].update(resultats)
        v["le"] = time.time()
        deja = d.setdefault("notifie", {})
        for i, r in resultats.items():
            if r["a_jour"] is False and r["disponible"] and deja.get(i) != r["disponible"]:
                deja[i] = r["disponible"]
                nouveaux.append({"id": i, "nom": r["nom"], "installee": r["installee"],
                                 "disponible": r["disponible"]})
    for n in nouveaux:
        _publier("disponible", n)
    return lire()


def _a_reessayer() -> bool:
    return any(c.get("reessayer") for c in (lire().get("verification") or {}).get("composants", {}).values())


async def boucle(intervalle: float, premier: float = PREMIER_PASSAGE_S) -> None:
    await asyncio.sleep(premier)
    while True:
        try:
            await asyncio.to_thread(verifier)
        except Exception:  # noqa: BLE001 — une passe ratée n'arrête pas la veille
            logger.warning("vérification des mises à jour en échec", exc_info=True)
        await asyncio.sleep(min(intervalle, REESSAI_S) if _a_reessayer() else intervalle)


def intervalle_s() -> float:
    try:
        return max(0.0, float(os.environ.get("HERMES_MAJ_INTERVALLE_S", INTERVALLE_PAR_DEFAUT_S)))
    except ValueError:
        return INTERVALLE_PAR_DEFAUT_S


def demarrer() -> Optional[asyncio.Task]:
    global _tache
    reprendre_apres_redemarrage()
    intervalle = intervalle_s()
    if intervalle <= 0:
        logger.info("vérification automatique des mises à jour désactivée")
        return None
    if _tache is None or _tache.done():
        _tache = asyncio.get_running_loop().create_task(boucle(intervalle), name="verification-maj")
    return _tache


async def arreter() -> None:
    global _tache
    if _tache is not None:
        _tache.cancel()
        try:
            await _tache
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        _tache = None


# ── conditions ───────────────────────────────────────────────────────

def bloquants(*, operation_admise: Optional[str] = None) -> list[str]:
    """Pourquoi on ne peut pas mettre à jour **maintenant**. Une source
    illisible bloque aussi : ne pas savoir n'est pas « libre ».
    `operation_admise` : l'opération qui relit les conditions entre deux
    composants ne se bloque pas elle-même (le 2026-11-27, llama.cpp était
    refusé « une mise à jour est déjà en cours » derrière l'agent)."""
    raisons: list[str] = []
    try:
        from backend.runtime.execution_lease import get_execution_scheduler

        actifs = get_execution_scheduler().etat().get("actifs") or []
        if actifs:
            sources = sorted({str(b.get("source", "?")) for b in actifs})
            raisons.append(f"{len(actifs)} bail(s) d'exécution actif(s) : {', '.join(sources)}")
    except Exception as exc:  # noqa: BLE001
        raisons.append(f"baux illisibles : {exc}")
    try:
        from backend.benchmark_suite.qualif.campagne import campagne_active

        if campagne_active():
            raisons.append("une campagne de qualification tourne")
    except Exception as exc:  # noqa: BLE001
        raisons.append(f"campagnes de qualification illisibles : {exc}")
    try:
        from backend.model_intelligence.campagne_catalogue import get_campagne_catalogue

        e = get_campagne_catalogue().etat_actuel()
        if e is not None and getattr(e, "statut", "") in ("en_cours", "running"):
            raisons.append("une campagne de catalogue tourne")
    except Exception as exc:  # noqa: BLE001
        raisons.append(f"campagne de catalogue illisible : {exc}")
    try:
        from backend.mission import pilote

        vivantes = pilote.vivantes()
        if vivantes:
            raisons.append(f"{len(vivantes)} exécution(s) en cours")
    except Exception as exc:  # noqa: BLE001
        raisons.append(f"exécutions illisibles : {exc}")
    from backend.installation import service as installation

    if installation.en_cours():
        raisons.append(f"{installation.en_cours()} est en cours d'installation")
    op = (lire().get("operation") or {})
    if op.get("statut") == "en_cours" and op.get("id") != operation_admise:
        raisons.append("une mise à jour est déjà en cours")
    return raisons


# ── journal de l'opération ───────────────────────────────────────────

def noter(message: str) -> None:
    entree = {"t": time.time(), "message": message}
    with _verrou() as d:
        op = d.get("operation")
        if op is None:
            return
        op.setdefault("journal", []).append(entree)
        del op["journal"][:-JOURNAL_MAX]
        id_courant = op.get("en_cours") or ""
    logger.info("maj : %s", message)
    _publier("etape", {"composant": id_courant, "message": message})


def _commencer_composant(id_: str) -> None:
    with _verrou() as d:
        d["operation"]["en_cours"] = id_
    _publier("composant", {"composant": id_, "etat": "en_cours"})


def terminer_composant(id_: str, ok: bool, message: str, *, redemarrage: bool = False) -> None:
    with _verrou() as d:
        op = d.get("operation")
        if op is None:
            return
        op.setdefault("resultats", {})[id_] = {"ok": ok, "message": message, "fini_le": time.time()}
        op.setdefault("journal", []).append({"t": time.time(), "message": f"{_c.NOMS.get(id_, id_)} : {message}"})
        if redemarrage:
            op["redemarrage_requis"] = True
        restants = [i for i in op["composants"] if i not in op["resultats"]]
        op["en_cours"] = None
        if not restants:
            _clore(d, op)
        termine = not restants
        statut = op["statut"]
    _publier("composant", {"composant": id_, "etat": "reussi" if ok else "echoue", "message": message})
    if termine:
        _publier("terminee", {"operation": op["id"], "statut": statut})


def _clore(d: dict, op: dict) -> None:
    resultats = op.get("resultats") or {}
    op["statut"] = "terminee" if resultats and all(r["ok"] for r in resultats.values()) else "echouee"
    op["fini_le"] = time.time()
    historique = d.setdefault("historique", [])
    historique.insert(0, {k: op[k] for k in ("id", "debut", "fini_le", "composants", "statut", "resultats")
                          if k in op})
    del historique[HISTORIQUE_MAX:]


def reprendre_apres_redemarrage() -> None:
    """Une opération `en_cours` dont le composant tournait **dans** l'ancien
    backend est perdue : elle est dite interrompue, jamais laissée « en
    cours » pour toujours. Celle de Hermes OS tourne dans sa propre unité :
    tant que l'unité vit, elle continue."""
    with _verrou() as d:
        op = d.get("operation")
        if not op or op.get("statut") != "en_cours":
            return
        courant = op.get("en_cours")
        if courant == _c.HERMES_OS and (_unite_active() or _exe_en_cours(op["id"])):
            return
        if courant is None and not op.get("resultats") and op.get("composants"):
            courant = op["composants"][0]
        restants = [i for i in op["composants"] if i not in op.setdefault("resultats", {})]
        for i in restants:
            op["resultats"][i] = {"ok": False, "fini_le": time.time(),
                                  "message": "interrompue par un redémarrage du backend"}
        op["en_cours"] = None
        _clore(d, op)


def _exe_en_cours(op: str) -> bool:
    """Le programme de `installer/maj_windows.py` vit, ou a fini et attend que `relever_exe` lise son résultat."""
    from backend.maj import exe

    return exe.suivi(op) is not None or exe.ordre_recent(op)


def relever_exe() -> None:
    """Reprend dans l'opération ce que le programme de mise à jour Windows a écrit pendant que ce backend était arrêté."""
    from backend.maj import exe

    op = lire().get("operation") or {}
    if op.get("statut") != "en_cours" or op.get("en_cours") != _c.HERMES_OS or exe.fiche_installee() is None:
        return
    s = exe.suivi(op["id"])
    if s is None:
        if not op.get("confiee") or exe.ordre_recent(op["id"]):
            return
        s = {"journal": [], "fini": True, "ok": False, "message": "le programme de mise à jour n'a pas démarré"}
    with _verrou() as d:
        op = d["operation"]
        op.setdefault("journal", []).extend(s["journal"][op.get("suivi_lu", 0):])
        op["suivi_lu"] = len(s["journal"])
    if s["fini"]:
        terminer_composant(_c.HERMES_OS, bool(s["ok"]), s["message"])
        verifier([_c.HERMES_OS])
    elif not s["vivant"]:
        terminer_composant(_c.HERMES_OS, False, "le programme de mise à jour s'est arrêté sans conclure")


def _unite_active() -> bool:
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", f"{UNITE_HERMES_OS}.service"],
                           capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
        return r.stdout.strip() in ("active", "activating")
    except (OSError, subprocess.SubprocessError):
        return False


# ── application ──────────────────────────────────────────────────────

class MajRefusee(RuntimeError):
    pass


_boucle: Optional[asyncio.AbstractEventLoop] = None


def _arreter_llama_inactif() -> None:
    """Sur la boucle du backend : le verrou du gestionnaire lui appartient,
    et l'arrêter depuis une boucle neuve lèverait « bound to a different
    event loop »."""
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    if _boucle is None:
        raise RuntimeError("boucle du backend inconnue : llama-server non arrêté")
    asyncio.run_coroutine_threadsafe(get_llamacpp_server_manager().stop(), _boucle).result(timeout=120)


def _executer_agent(cible: str) -> tuple[bool, str, bool]:
    from backend.maj import agent

    return True, agent.mettre_a_jour(cible, noter), False


def _executer_llamacpp(cible: str) -> tuple[bool, str, bool]:
    from backend.maj import llamacpp

    message, redemarrer = llamacpp.mettre_a_jour(cible, noter, arreter_llama=_arreter_llama_inactif)
    return True, message, redemarrer


def _executer_strata(cible: str) -> tuple[bool, str, bool]:
    from backend.maj import strata

    return True, strata.mettre_a_jour(cible, noter, arreter_llama=_arreter_llama_inactif), False


def _executer_graphify(cible: str) -> tuple[bool, str, bool]:
    from backend.maj import graphify

    return True, graphify.mettre_a_jour(cible, noter), False


def _lancer_hermes_os() -> None:
    """Dans une unité transitoire : elle survit au redémarrage du backend."""
    from backend.maj import exe

    if exe.fiche_installee() is not None:
        op = lire()["operation"]
        exe.lancer(op["id"], noter, version_attendue=op["cibles"][_c.HERMES_OS])
        with _verrou() as d:
            d["operation"]["confiee"] = True
        return
    python = str(_c.INSTALLATION / ".venv" / "bin" / "python")
    cmd = ["systemd-run", "--user", f"--unit={UNITE_HERMES_OS}", "--collect", "--quiet",
           f"--working-directory={_c.INSTALLATION}", python, "-m", "backend.maj.travailleur_hermes_os"]
    if not _c.chez_l_auteur():
        cmd += ["--ref", _c.derniere_version_publiee(_c.INSTALLATION)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"systemd-run a refusé : {(r.stderr or r.stdout).strip()}")


EXECUTANTS: dict[str, Callable[[str], tuple[bool, str, bool]]] = {
    _c.HERMES_AGENT: _executer_agent,
    _c.LLAMACPP: _executer_llamacpp,
    _c.STRATA: _executer_strata,
    _c.GRAPHIFY: _executer_graphify,
}


def lancer(ids: list[str], *, conditions: Optional[Callable[[], list[str]]] = None,
           executants: Optional[dict[str, Callable[[str], tuple[bool, str, bool]]]] = None,
           lancer_hermes_os: Callable[[], None] = _lancer_hermes_os,
           en_fil: bool = True) -> dict:
    """Démarre l'opération et rend son état ; lève `MajRefusee` sans rien
    toucher si une condition manque."""
    global _fil, _boucle
    try:
        _boucle = asyncio.get_running_loop()
    except RuntimeError:
        pass
    executants = executants or EXECUTANTS
    par_defaut = conditions is None
    conditions = conditions or bloquants
    inconnus = [i for i in ids if i not in _c.NOMS]
    if not ids or inconnus:
        raise MajRefusee(f"composants inconnus : {inconnus or 'aucun demandé'}")
    # Le bouton absent ne suffit pas : une vérification gardée d'avant, ou un appel direct, installerait un agent jamais essayé.
    if reserves := [_c.NOMS[i] for i in ids if i not in _c.verificateurs()]:
        raise MajRefusee(f"{', '.join(reserves)} : livré avec Hermes OS, à la version essayée avec lui. Il se met à jour avec Hermes OS")
    raisons = conditions()
    if raisons:
        raise MajRefusee("mise à jour impossible maintenant : " + " ; ".join(raisons))
    connus = (lire().get("verification") or {}).get("composants") or {}
    cibles: dict[str, str] = {}
    for i in ids:
        e = connus.get(i)
        if not e:
            raise MajRefusee(f"{_c.NOMS[i]} n'a pas été vérifié : lancer une recherche d'abord")
        if e.get("annonce"):
            raise MajRefusee(f"{_c.NOMS[i]} s'installe avec la mise à jour du système, pas par Hermes OS")
        if e.get("bloque"):
            raise MajRefusee(f"{_c.NOMS[i]} : {e['bloque']}")
        if e.get("a_jour") is not False or not e.get("disponible"):
            raise MajRefusee(f"{_c.NOMS[i]} : aucune mise à jour connue à appliquer")
        cibles[i] = e["disponible"]
    ordre = [i for i in _c.ORDRE if i in cibles]
    op = {"id": uuid.uuid4().hex[:12], "debut": time.time(), "composants": ordre, "cibles": cibles,
          "statut": "en_cours", "en_cours": None, "journal": [], "resultats": {}, "redemarrage_requis": False}
    with _verrou() as d:
        if (d.get("operation") or {}).get("statut") == "en_cours":
            raise MajRefusee("une mise à jour est déjà en cours")
        d["operation"] = op
    if par_defaut:
        conditions = lambda: bloquants(operation_admise=op["id"])  # noqa: E731

    def travail() -> None:
        for i in ordre:
            if i != ordre[0]:
                raisons = conditions()
                if raisons:
                    terminer_composant(i, False, "non lancée : " + " ; ".join(raisons))
                    continue
            _commencer_composant(i)
            if i == _c.HERMES_OS:
                try:
                    noter("lancement dans un programme séparé (le backend va redémarrer)")
                    lancer_hermes_os()
                except Exception as exc:  # noqa: BLE001
                    terminer_composant(i, False, str(exc))
                return  # l'unité termine l'opération
            try:
                ok, message, redemarrer = executants[i](cibles[i])
            except Exception as exc:  # noqa: BLE001 — dit dans le résultat
                ok, message, redemarrer = False, str(exc), False
            terminer_composant(i, ok, message, redemarrage=redemarrer)
        try:
            verifier([i for i in ordre if i != _c.HERMES_OS])
        except Exception:  # noqa: BLE001
            logger.warning("revérification après mise à jour en échec", exc_info=True)

    if en_fil:
        _fil = threading.Thread(target=travail, name="mise-a-jour", daemon=True)
        _fil.start()
    else:
        travail()
    return lire()


def revenir_llamacpp() -> str:
    raisons = bloquants()
    if raisons:
        raise MajRefusee("retour impossible maintenant : " + " ; ".join(raisons))
    from backend.maj import llamacpp

    message = llamacpp.revenir()
    verifier([_c.LLAMACPP])
    return message


def revenir_strata() -> str:
    raisons = bloquants()
    if raisons:
        raise MajRefusee("retour impossible maintenant : " + " ; ".join(raisons))
    from backend.maj import strata

    message = strata.revenir()
    verifier([_c.STRATA])
    return message


def vue() -> dict:
    """Ce que le Cockpit affiche."""
    from backend.maj import exe

    try:
        relever_exe()
    except Exception:  # noqa: BLE001 — l'écran s'affiche quand même, la lecture suivante réessaie
        logger.warning("suivi de la mise à jour illisible", exc_info=True)
    d = lire()
    try:
        raisons = bloquants()
    except Exception as exc:  # noqa: BLE001
        raisons = [str(exc)]
    from backend.maj import llamacpp, strata

    verification = d.get("verification") or {"composants": {}}
    # Ce qui a été vérifié avant que ce PC n'y ait plus droit reste au dossier, et ne s'affiche plus.
    visibles = _c.verificateurs()
    verification = {**verification, "composants": {i: e for i, e in (verification.get("composants") or {}).items() if i in visibles}}
    return {
        "verification": verification,
        "operation": d.get("operation"),
        "historique": d.get("historique") or [],
        "bloquants": raisons,
        "llamacpp_precedent": llamacpp.lien_precedent().is_symlink(),
        "strata_precedent": strata.lien_precedent().is_symlink(),
        "intervalle_s": intervalle_s(),
        "canal": exe.canal() if exe.fiche_installee() is not None else None,
        "source_signee": bool(exe.source_signee()),
        "peut_publier": _c.chez_l_auteur(),
    }
