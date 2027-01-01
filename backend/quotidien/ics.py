"""Lire et écrire le format des agendas (iCalendar, RFC 5545) : de quoi montrer une semaine, pas une bibliothèque de plus.

Chaque rendez-vous sort avec son heure réelle, fuseau compris, et une répétition se déplie sur la période demandée. Une ligne qui ne se
comprend pas fait perdre ce rendez-vous-là, jamais l'agenda entier.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger("hermes_os.quotidien.ics")
OCCURRENCES_MAX = 400


def _lignes(texte: str) -> Iterator[tuple[str, dict[str, str], str]]:
    """`(nom, paramètres, valeur)`, une fois les lignes repliées recollées."""
    for ligne in re.sub(r"\r?\n[ \t]", "", texte).splitlines():
        trouve = re.match(r'([A-Za-z0-9-]+)((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^;:"]*))*):(.*)$', ligne)
        if trouve:
            parametres = dict(p.split("=", 1) for p in re.findall(r';([A-Za-z0-9-]+=(?:"[^"]*"|[^;:"]*))', trouve[2]))
            yield trouve[1].upper(), {k.upper(): v.strip('"') for k, v in parametres.items()}, trouve[3]


def _texte(v: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: " " if m[1] in "nN" else m[1], v).strip()


def _moment(valeur: str, parametres: dict[str, str]) -> tuple[datetime, bool]:
    """`(moment, journée entière)`. Sans fuseau, c'est l'heure du lieu où l'on se trouve."""
    if parametres.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", valeur):
        return datetime.strptime(valeur[:8], "%Y%m%d"), True
    if valeur.endswith("Z"):
        return datetime.strptime(valeur, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), False
    lu = datetime.strptime(valeur, "%Y%m%dT%H%M%S")
    if nom := parametres.get("TZID"):
        try:
            return lu.replace(tzinfo=ZoneInfo(nom)), False
        except (ZoneInfoNotFoundError, ValueError):
            # Windows n'a pas de base de fuseaux et `tzdata` n'est pas livré : un appel à 10 h de New York s'affichait à 10 h ici (2026-12-29).
            # `dateutil` porte la sienne, et connaît les noms de Windows qu'écrit Outlook.
            from dateutil import tz

            if fuseau := tz.gettz(nom):
                return lu.replace(tzinfo=fuseau), False
            logger.debug("fuseau inconnu : %s", nom)
    return lu, False


def _repetitions(debut: datetime, regle: str, du: datetime, au: datetime) -> list[datetime]:
    from dateutil.rrule import rrulestr

    if re.search(r"FREQ=(SECONDLY|MINUTELY|HOURLY)", regle):  # aucun agenda réel ; dépliée depuis 1970, elle bloquerait la lecture
        raise ValueError("répétition trop serrée")
    if debut.tzinfo is None:  # UNTIL en UTC et début sans fuseau : la bibliothèque refuse le mélange
        regle = re.sub(r"(UNTIL=\d{8}T\d{6})Z", r"\1", regle)
    elif re.search(r"UNTIL=\d{8}(;|$)", regle):
        regle = re.sub(r"UNTIL=(\d{8})", r"UNTIL=\1T235959Z", regle)
    bornes = [b.astimezone(debut.tzinfo) if debut.tzinfo else b.astimezone().replace(tzinfo=None) for b in (du, au)]
    return rrulestr(regle, dtstart=debut).between(bornes[0], bornes[1], inc=True)[:OCCURRENCES_MAX]


def _duree(e: dict[str, Any]) -> float:
    """Une heure quand la fin ne se lit pas."""
    try:
        return max(e["fin"].timestamp() - e["debut"].timestamp(), 0.0) if "fin" in e else 3600.0
    except (ValueError, OverflowError):
        return 3600.0


def deplacer(texte: str, debut: datetime) -> str:
    """Le même rendez-vous, au même format, à une autre heure et de même durée. Le reste (invités, notes, alarmes) ne bouge pas."""
    lignes = re.sub(r"\r?\n[ \t]", "", texte).splitlines()
    lu: dict[str, tuple[int, datetime, bool]] = {}
    dedans, profondeur = False, 0
    for n, ligne in enumerate(lignes):
        for nom, p, v in _lignes(ligne):
            if nom == "BEGIN":
                profondeur += dedans
                dedans = dedans or v.upper() == "VEVENT"
            elif nom == "END":
                if profondeur:
                    profondeur -= 1
                elif v.upper() == "VEVENT":
                    dedans = False
            elif dedans and not profondeur:
                if nom in ("RRULE", "RDATE", "RECURRENCE-ID"):
                    raise ValueError("répétition")
                if nom in ("DTSTART", "DTEND"):
                    lu[nom] = (n, *_moment(v, p))
    if "DTSTART" not in lu or lu["DTSTART"][2]:
        raise ValueError("journée entière")
    ecart = lu["DTEND"][1].timestamp() - lu["DTSTART"][1].timestamp() if "DTEND" in lu else 0.0
    for nom, moment in (("DTSTART", debut.timestamp()), ("DTEND", debut.timestamp() + ecart)):
        if nom in lu:
            lignes[lu[nom][0]] = f"{nom}:{datetime.fromtimestamp(moment, timezone.utc):%Y%m%dT%H%M%SZ}"
    return "\r\n".join([*lignes, ""])


def lire(texte: str, du: datetime, au: datetime) -> list[dict[str, Any]]:
    """Les rendez-vous qui commencent entre deux moments (avec fuseau) : `uid, titre, debut, entier, lieu`."""
    evenements: list[dict[str, Any]] = []
    courant: Optional[dict[str, Any]] = None
    profondeur = 0
    for nom, p, v in _lignes(texte):
        if nom == "BEGIN":
            if v.upper() == "VEVENT":
                courant, profondeur = {"exclus": []}, 0
            elif courant is not None:
                profondeur += 1  # une alarme a son propre titre et sa propre date
        elif nom == "END":
            if v.upper() == "VEVENT" and courant is not None:
                evenements.append(courant)
                courant = None
            elif profondeur:
                profondeur -= 1
        elif courant is not None and not profondeur:
            try:
                if nom == "DTSTART":
                    courant["debut"], courant["entier"] = _moment(v, p)
                elif nom == "DTEND":
                    courant["fin"] = _moment(v, p)[0]
                elif nom == "RECURRENCE-ID":
                    courant["remplace"] = _moment(v, p)[0]
                elif nom == "EXDATE":
                    courant["exclus"] += [_moment(x, p)[0] for x in v.split(",")]
                elif nom in ("SUMMARY", "LOCATION", "UID", "RRULE", "STATUS"):
                    courant[nom.lower()] = v if nom == "RRULE" else _texte(v)
            except ValueError:
                logger.debug("ligne d'agenda illisible : %s", nom)
    remplaces: dict[str, set[float]] = {}
    for e in evenements:
        if "remplace" in e:
            remplaces.setdefault(e.get("uid", ""), set()).add(e["remplace"].timestamp())
    sortie = []
    for e in evenements:
        if "debut" not in e or e.get("status", "").upper() == "CANCELLED":
            continue
        dates = [e["debut"]]
        if e.get("rrule") and "remplace" not in e:
            try:
                dates = _repetitions(e["debut"], e["rrule"], du, au)
            except (ValueError, TypeError):
                logger.debug("répétition illisible : %s", e["rrule"])
            exclus = {x.timestamp() for x in e["exclus"]} | remplaces.get(e.get("uid", ""), set())
            dates = [d for d in dates if d.timestamp() not in exclus]
        sortie += [{"uid": e.get("uid", ""), "titre": (e.get("summary") or "Sans titre")[:200], "debut": d.timestamp(), "entier": e["entier"],
                    "lieu": e.get("location", "")[:200],
                    "fin": d.timestamp() + _duree(e)} for d in dates if du.timestamp() <= d.timestamp() < au.timestamp()]
    return sorted(sortie, key=lambda x: x["debut"])


def _echapper(v: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", v).replace("\r", "").replace("\n", "\\n")


def ecrire(uid: str, titre: str, debut: float) -> str:
    """Un rendez-vous d'une heure, prêt pour un serveur CalDAV."""
    d = datetime.fromtimestamp(debut, timezone.utc)
    lignes = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Hermes OS//Quotidien//FR", "BEGIN:VEVENT", f"UID:{_echapper(uid)}",
              f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", f"DTSTART:{d:%Y%m%dT%H%M%SZ}",
              f"DTEND:{d + timedelta(hours=1):%Y%m%dT%H%M%SZ}", f"SUMMARY:{_echapper(titre)}", "END:VEVENT", "END:VCALENDAR", ""]
    return "\r\n".join(lignes)
