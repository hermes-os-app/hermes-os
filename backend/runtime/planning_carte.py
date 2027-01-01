"""Le planning de la carte graphique : qui la tient, jusqu'à quand, qui attend, et à qui elle est promise (audit E5).

Seize gigaoctets se partagent entre le Studio, le chat, l'Atelier, Jarvis et les routines, et les sessions de Claude se
réservaient la carte dans un fichier de `/tmp` que Hermes OS ne montrait pas. Ici, une seule lecture de quatre sources
qui existent déjà : les baux de l'ordonnanceur, la file du Studio, ce fichier, et l'heure des routines.

**La réservation horaire.** « Réserver pour le Studio ce soir » écarte les travaux de fond pendant une plage. La règle
est posée au seul endroit où tout le monde demande la carte, `CanonicalExecutionScheduler.accorder` : une source de
`SOURCES_DE_FOND` y est refusée. Un travail qui sait patienter appelle d'abord `laisser_passer`, avant que son délai
ou son budget ne commence à courir. L'Atelier ne passe que par là : ses missions portent la même source qu'une mission
demandée par l'opérateur, qui, elle, ne doit pas attendre. Un travail déjà en cours finit son étape."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, HTTPException

from backend.core import etat

logger = logging.getLogger("hermes_os.runtime.planning_carte")

JOUR_S = 24 * 3600.0
#: Ce que la frise montre du passé, pour qu'un travail commencé il y a une heure se voie commencer.
PASSE_S = 2 * 3600.0
#: Une réservation oubliée ne doit pas priver l'Atelier de sa nuit entière et de la journée suivante.
RESERVATION_MAX_S = 12 * 3600.0
#: La réservation peut être retirée à tout moment : un travail qui patiente la relit à ce rythme.
SONDE_S = 15.0

#: Convention des sessions Claude sur cette machine : `{"pid": …, "travail": "…"}`, valable tant que le pid vit.
FICHIER_DES_SESSIONS = Path("/tmp/hermes-carte.json")

#: Les sources de bail qu'une réservation écarte. Le chat, Jarvis, les routines (dont le briefing, attendu à heure fixe),
#: les missions demandées à la main et les mises à jour n'y sont pas.
SOURCES_DE_FOND = frozenset({"qualification", "banc_skill", "banc_reconnu", "shadow", "embedding", "essais_lents", "essai_de_nuit"})

USAGES = (("studio", "Studio"), ("chat", "Chat"), ("jarvis", "Voix"), ("missions", "Missions et Atelier"),
          ("routines", "Routines et briefing"), ("bancs", "Bancs d'essai"), ("claude", "Sessions Claude"),
          ("autres", "Autres demandes"))
_NOMS = dict(USAGES)


class ReservationRefusee(ValueError):
    """Dit à l'opérateur tel quel."""


def usage_de(source: str) -> str:
    s = source.removeprefix("implicite:")
    if s == "studio":
        return "studio"
    if s.startswith("assistant"):
        return "chat"
    if s.startswith("jarvis") or s == "voix":
        return "jarvis"
    if s.startswith("mission"):
        return "missions"
    if s == "routines_agent":
        return "routines"
    if s in ("qualification", "banc_skill", "banc_reconnu", "shadow"):
        return "bancs"
    return "autres"


# ── La réservation ─────────────────────────────────────────────────────

_verrou = threading.Lock()


def _fichier() -> Path:
    return etat.chemin("config", "carte.json")


def reservation(maintenant: Optional[float] = None) -> Optional[dict[str, float]]:
    """La réservation enregistrée, à venir ou en cours ; `None` quand elle est passée. Un fichier abîmé ne bloque rien."""
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        r = {"debut": float(d["debut"]), "fin": float(d["fin"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("réservation de la carte illisible : ignorée", exc_info=True)
        return None
    return r if r["fin"] > (time.time() if maintenant is None else maintenant) else None


def reservation_active(maintenant: Optional[float] = None) -> Optional[dict[str, float]]:
    maintenant = time.time() if maintenant is None else maintenant
    r = reservation(maintenant)
    return r if r and r["debut"] <= maintenant else None


def reserver(debut: str, fin: str, maintenant: Optional[float] = None) -> dict[str, float]:
    """`debut` et `fin` en « HH:MM », heure locale : la prochaine plage qui n'est pas encore finie."""
    ici = datetime.fromtimestamp(time.time() if maintenant is None else maintenant)
    try:
        d, f = (ici.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
                for t in (datetime.strptime(debut, "%H:%M"), datetime.strptime(fin, "%H:%M")))
    except (TypeError, ValueError) as exc:
        raise ReservationRefusee("Donne une heure de début et une heure de fin.") from exc
    if d == f:
        raise ReservationRefusee("Le début et la fin sont à la même heure.")
    if f < d:
        # 22 h à 2 h, demandé à 1 h du matin : la plage a commencé hier soir.
        d, f = (d - timedelta(days=1), f) if ici < f else (d, f + timedelta(days=1))
    if f <= ici:
        d, f = d + timedelta(days=1), f + timedelta(days=1)
    r = {"debut": d.timestamp(), "fin": f.timestamp()}
    if r["fin"] - r["debut"] > RESERVATION_MAX_S:
        raise ReservationRefusee(f"Une réservation dure {RESERVATION_MAX_S / 3600:.0f} h au plus.")
    with _verrou:
        cible = _fichier()
        tampon = cible.with_suffix(".tmp")
        tampon.write_text(json.dumps(r), encoding="utf-8")
        tampon.replace(cible)
    return r


def liberer() -> None:
    with _verrou:
        _fichier().unlink(missing_ok=True)


def refus_de_fond(source: str) -> str:
    """Pourquoi cette source doit laisser la carte maintenant, ou « »."""
    if source.removeprefix("implicite:") not in SOURCES_DE_FOND:
        return ""
    r = reservation_active()
    return f"la carte est réservée au Studio jusqu'à {_heure(r['fin'])}" if r else ""


#: Les travaux qui patientent dans `laisser_passer`, pour l'écran : ils n'ont pas encore demandé de bail.
_patients: dict[object, dict[str, Any]] = {}


async def laisser_passer(qui: str, *, arret: Callable[[], bool] = lambda: False) -> float:
    """Attendre la fin de la réservation avant de demander la carte. Rend les secondes attendues, pour que l'appelant
    les retire de son propre budget."""
    debut, jeton = time.monotonic(), object()
    try:
        while (r := reservation_active()) and not arret():
            if jeton not in _patients:
                logger.info("%s attend la fin de la réservation du Studio (%s)", qui, _heure(r["fin"]))
                _patients[jeton] = {"qui": qui, "depuis": time.time()}
            await asyncio.sleep(min(SONDE_S, max(0.05, r["fin"] - time.time())))
    finally:
        _patients.pop(jeton, None)
    return time.monotonic() - debut


# ── Ce que l'écran montre ──────────────────────────────────────────────

def _heure(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%H h %M")


def session_claude() -> Optional[dict[str, Any]]:
    """La réservation d'une session Claude, si le programme qui l'a posée vit encore."""
    import psutil

    try:
        d = json.loads(FICHIER_DES_SESSIONS.read_text(encoding="utf-8"))
        pid, depuis = int(d["pid"]), FICHIER_DES_SESSIONS.stat().st_mtime
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pid <= 0 or not psutil.pid_exists(pid):
        return None
    return {"travail": str(d.get("travail") or "travail non précisé")[:160], "depuis": depuis}


def _file_du_studio(maintenant: float) -> Optional[dict[str, Any]]:
    """Le plan en cours, ceux qui suivent, et l'heure de fin quand la durée de chacun est connue."""
    from backend.studio import rendus, routes
    from backend.studio.file_de_nuit import echeance_du_briefing

    if routes._nuit is None or not routes._nuit.is_alive() or routes._file is None:
        return None
    plans = [p for p in list(routes._file.plans) if p.etat.value in ("en_cours", "en_attente")]
    if not plans:
        return None
    typiques = rendus.minutes_typiques()
    reste, inconnus = 0.0, 0
    for p in plans:
        minutes = p.minutes_prevues or typiques.get(p.gabarit) or 0.0
        inconnus += not minutes
        fait = (maintenant - p.debut) if p.etat.value == "en_cours" and p.debut else 0.0
        reste += max(0.0, minutes * 60 - fait)
    limite = echeance_du_briefing(maintenant)
    fin = None if inconnus else min(maintenant + reste, limite or float("inf"))
    return {"en_cours": next((p.identifiant for p in plans if p.etat.value == "en_cours"), ""),
            "debut": min((p.debut for p in plans if p.debut), default=maintenant),
            "attente": sum(p.etat.value == "en_attente" for p in plans), "fin": fin, "inconnus": inconnus}


def _routines(jusqua: float) -> list[dict[str, Any]]:
    from backend.services import routines_agent as ra

    prevues = [(ra._echeance(j), str(j.get("name") or "Routine")) for j in ra.routines_du_disque().values()
               if ra.actif(j) and ra.statut(j) == ra.APPROUVEE]
    return [{"debut": t, "nom": nom} for t, nom in sorted((x for x in prevues if x[0]), key=lambda x: x[0]) if t <= jusqua]


def _sans_echec(lire: Callable[..., Any], *args: Any, defaut: Any = None) -> Any:
    """Une source illisible ne ferme pas la frise : les autres restent vraies."""
    try:
        return lire(*args)
    except Exception:  # noqa: BLE001
        logger.warning("planning de la carte : %s illisible", getattr(lire, "__name__", lire), exc_info=True)
        return defaut


def planning(maintenant: Optional[float] = None) -> dict[str, Any]:
    from backend.runtime.execution_lease import get_execution_scheduler

    maintenant = time.time() if maintenant is None else maintenant
    debut = maintenant - PASSE_S
    fin = debut + JOUR_S
    ordo = get_execution_scheduler().etat()
    segments: dict[str, list[dict[str, Any]]] = {cle: [] for cle, _ in USAGES}
    phrases: dict[str, list[str]] = {cle: [] for cle, _ in USAGES}
    tient: list[str] = []
    attente = [f"{_NOMS[usage_de(a['source'])]} attend depuis {_heure(a['depuis'])} que « {_NOMS[usage_de(a['tenant'])]} » ait fini."
               for a in ordo["en_attente"]]
    attente += [f"{p['qui']} attend depuis {_heure(p['depuis'])} la fin de la réservation du Studio." for p in _patients.values()]

    def poser(cle: str, genre: str, d: float, f: Optional[float], texte: str, modele: str = "") -> None:
        segments[cle].append({"genre": genre, "debut": max(d, debut), "fin": f, "texte": texte, "modele": modele})
        phrases[cle].append(texte)

    file = _sans_echec(_file_du_studio, maintenant)
    for bail in ordo["actifs"]:
        if bail["reservation"] == "hors_carte":
            continue
        cle = usage_de(bail["source"])
        if bail["reservation"] == "en_admission":
            attente.append(f"{_NOMS[cle]} attend de la place sur la carte.")
            continue
        depuis = bail["accorde_a"] or maintenant
        jusque = file["fin"] if file and cle == "studio" else None
        poser(cle, "en_cours", depuis, jusque, f"En cours depuis {_heure(depuis)}, "
              + (f"fini vers {_heure(jusque)}." if jusque else "heure de fin inconnue."), bail["model"])
        tient.append(_NOMS[cle])
    if file:
        if not segments["studio"]:
            poser("studio", "en_cours" if file["en_cours"] else "prevu", file["debut"], file["fin"],
                  "La file est ouverte" + (f", finie vers {_heure(file['fin'])}." if file["fin"] else ", heure de fin inconnue."))
        if file["attente"]:
            phrases["studio"].append(f"{file['attente']} rendu{'s' if file['attente'] > 1 else ''} en attente.")
        if file["inconnus"]:
            phrases["studio"].append(f"{file['inconnus']} rendu{'s' if file['inconnus'] > 1 else ''} sans durée connue.")
    claude = _sans_echec(session_claude)
    if claude:
        poser("claude", "en_cours", claude["depuis"], None,
              f"« {claude['travail']} », depuis {_heure(claude['depuis'])}, heure de fin inconnue.")
        tient.append(_NOMS["claude"])
    for r in _sans_echec(_routines, fin, defaut=[]):
        poser("routines", "prevu", r["debut"], None, f"« {r['nom']} » à {_heure(r['debut'])}."
              if r["debut"] > maintenant else f"« {r['nom']} » devait partir à {_heure(r['debut'])}.")
    promesse = reservation(maintenant)
    if promesse:
        poser("studio", "reserve", promesse["debut"], promesse["fin"],
              f"Réservée de {_heure(promesse['debut'])} à {_heure(promesse['fin'])}.")

    noms = list(dict.fromkeys(tient))
    return {
        "maintenant": maintenant, "debut": debut, "fin": fin,
        "phrase": "La carte est libre." if not noms else
                  f"La carte sert à : {', '.join(noms)}.",
        "attente": attente,
        "reservation": promesse and {**promesse, "active": promesse["debut"] <= maintenant},
        "lignes": [{"usage": cle, "nom": nom, "phrase": " ".join(phrases[cle]) or "Rien en cours, rien de prévu.",
                    "segments": segments[cle]} for cle, nom in USAGES if cle != "autres" or segments[cle]],
    }


# ── Les routes ─────────────────────────────────────────────────────────

router = APIRouter(prefix="/resources", tags=["resources"])


@router.get("/carte")
def lire() -> dict[str, Any]:
    return planning()


@router.post("/carte/reservation")
def poser_la_reservation(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        reserver(str(corps.get("debut") or ""), str(corps.get("fin") or ""))
    except ReservationRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return planning()


@router.delete("/carte/reservation")
def retirer_la_reservation() -> dict[str, Any]:
    liberer()
    return planning()
