"""Gérer l'agenda depuis le chat et Jarvis : lire une période, trouver un trou, voir ce qui se chevauche, déplacer, annuler (2026-12-27).

Un rendez-vous de Hermes se change dans le carnet, et l'agenda relié suit. Un rendez-vous pris ailleurs ne se change que si l'agenda est
ouvert en écriture, un seul à la fois, jamais une répétition, et sa version d'avant est gardée pour revenir en arrière.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from backend.jarvis.carnet import carnet
from backend.jarvis import dates
from backend.mobile.commandes import normaliser
from backend.quotidien import agendas
from backend.quotidien.connexions import ConnexionRefusee

DUREE_S = 3600.0
JOURS_MAX = 62
HEURES = (8, 20)


def _jour(v: str, defaut: datetime) -> datetime:
    try:
        return datetime.fromisoformat(v).replace(tzinfo=None) if v else defaut
    except ValueError as exc:
        raise ConnexionRefusee("date illisible : 2027-01-05, ou 2027-01-05T14:30") from exc


def _dite(v: str) -> tuple[datetime, datetime] | None:
    """« jeudi », « cette semaine » : la règle calcule la date. Le modèle du chat prenait le 28 pour jeudi 31 (2026-12-27)."""
    p = dates.periode(normaliser(v), datetime.now()) if re.search(r"[a-z]{3}", v.lower()) else None
    return p[:2] if p else None


def moment(v: str) -> str:
    """Un instant à noter : une date écrite passe telle quelle, « jeudi à 14 h » est calculé, « jeudi » seul est refusé."""
    v = str(v or "").strip()
    if not re.search(r"[a-z]{3}", v.lower()):
        return v
    plat = normaliser(v)
    # « dans dix minutes » dit l'heure sans la nommer : refusé, l'agent se rabattait sur « lundi à 17 h 46 », la semaine d'après.
    dite = dates.nomme_une_heure(plat) or re.search(r"\bdans\b.*\b(?:minute|heure)s?\b", plat)
    trouve = dates.quand(plat, datetime.now()) if dite else None
    if trouve is None:
        raise ConnexionRefusee("il manque l'heure ou le jour : « jeudi à 14 h », ou 2027-01-05T14:30")
    return trouve[0].isoformat(timespec="minutes")


def _periode(du: str, au: str, jours: int) -> tuple[datetime, datetime]:
    if dit := _dite(du):
        du, au = dit[0].isoformat(), au or dit[1].isoformat()
    if dit := _dite(au):
        au = dit[1].isoformat()
    debut = _jour(du, datetime.now())
    fin = _jour(au, debut + timedelta(days=jours))
    if len(au) == 10:
        fin += timedelta(days=1)  # « jusqu'au 5 » comprend le 5
    if not debut < fin <= debut + timedelta(days=JOURS_MAX):
        raise ConnexionRefusee(f"période refusée : de un jour à {JOURS_MAX} jours")
    return debut, fin


def _vu(e: dict[str, Any]) -> dict[str, Any]:
    return {"id": e["id"], "titre": e["titre"], "debut": datetime.fromtimestamp(e["debut"]).isoformat(timespec="minutes"),
            **({"journee": True} if e.get("entier") else {}), **({"agenda": e["agenda"]} if e.get("agenda") else {})}


def lire(du: str = "", au: str = "") -> dict[str, Any]:
    debut, fin = _periode(du, au, 7)
    return {"du": debut.isoformat(timespec="minutes"), "au": fin.isoformat(timespec="minutes"),
            "periode": _en_clair(debut) if fin - debut <= timedelta(days=1) else f"du {_en_clair(debut)} au {_en_clair(fin - timedelta(seconds=1))} compris",
            "rendez_vous": [_vu(e) for e in carnet().evenements(debut.timestamp(), fin.timestamp())]}


def _fin(e: dict[str, Any]) -> float:
    return max(float(e.get("fin") or 0), e["debut"] + 60) if e.get("fin") else e["debut"] + DUREE_S


def conflits(debut: float, duree_s: float = DUREE_S, sauf: str = "") -> list[dict[str, Any]]:
    """Ce qui occupe déjà ce moment. Une journée entière (un anniversaire, des vacances) n'occupe pas une heure."""
    return [e for e in carnet().evenements(debut - 86400, debut + duree_s)
            if e["id"] != sauf and not e.get("entier") and _fin(e) > debut and e["debut"] < debut + duree_s]


JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def _en_clair(x: datetime) -> str:
    return f"{JOURS[x.weekday()]} {x.day}/{x.month:02d}"


def _heure(x: datetime) -> str:
    return f"{x.hour} h {x.minute:02d}" if x.minute else f"{x.hour} h"


def creneaux(du: str = "", au: str = "", minutes: Any = 60) -> dict[str, Any]:
    """Les moments libres entre 8 h et 20 h, les plus proches d'abord."""
    try:
        duree = timedelta(minutes=min(max(int(minutes or 60), 15), 720))
    except (TypeError, ValueError) as exc:
        raise ConnexionRefusee("durée illisible, en minutes") from exc
    debut, fin = _periode(du, au, 7)
    pris = [e for e in carnet().evenements(debut.timestamp() - 86400, fin.timestamp()) if not e.get("entier")]
    debut = max(debut, datetime.now())  # une heure passée n'est pas libre
    libres, jour = [], debut.replace(hour=0, minute=0, second=0, microsecond=0)
    while jour < fin and len(libres) < 20:
        a, soir = max(jour.replace(hour=HEURES[0]), debut), min(jour.replace(hour=HEURES[1]), fin)
        if reste := a.minute % 15 or a.second:
            a = (a + timedelta(minutes=15 - (a.minute % 15 if reste else 0))).replace(second=0, microsecond=0)
        for e in sorted(pris, key=lambda x: x["debut"]):
            d, f = datetime.fromtimestamp(e["debut"]), datetime.fromtimestamp(_fin(e))
            if f <= a or d >= soir:
                continue
            if d - a >= duree:
                libres.append((a, d))
            a = max(a, f)
        if soir - a >= duree:
            libres.append((a, soir))
        jour += timedelta(days=1)
    return {"libres": [{"du": x.isoformat(timespec="minutes"), "au": y.isoformat(timespec="minutes"),
                        "dit": f"{_en_clair(x)}, de {_heure(x)} à {_heure(y)}"} for x, y in libres[:20]], "heures": "de 8 h à 20 h"}


def _connu(ident: str) -> dict[str, Any]:
    maintenant = datetime.now().timestamp()
    for e in carnet().evenements(maintenant - 86400 * 60, maintenant + 86400 * 400):
        if e["id"] == ident:
            return e
    raise ConnexionRefusee("je ne trouve pas ce rendez-vous : relis l'agenda")


def deplacer(ident: str, debut: str) -> dict[str, Any]:
    e, vise = _connu(ident), _jour(moment(debut), datetime.now())
    if not debut:
        raise ConnexionRefusee("il manque le nouveau moment")
    if ident.startswith("ext:"):
        agendas.changer(ident, vise)
    else:
        carnet().deplacer(ident, vise.timestamp())
    return {**_vu({**e, "debut": vise.timestamp()}), "avant": _vu(e)["debut"], "chevauche": [x["titre"] for x in conflits(vise.timestamp(), sauf=ident)]}


def annuler(ident: str) -> dict[str, Any]:
    e = _connu(ident)
    if ident.startswith("ext:"):
        agendas.changer(ident, None)
    else:
        carnet().retirer(ident)
    return {**_vu(e), "annule": True}


def retablir() -> dict[str, Any]:
    return {"retabli": agendas.retablir()}
