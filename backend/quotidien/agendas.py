"""L'agenda de l'utilisateur, celui de son téléphone et de son travail, dans la semaine de Hermes.

Deux façons : une adresse secrète d'abonnement (Google, Apple, Outlook : lecture seule), ou un agenda CalDAV avec son mot de passe
d'application (Nextcloud, iCloud, Fastmail). Un seul agenda CalDAV peut recevoir ce qui se crée ici, et seulement si l'utilisateur l'a
choisi : Hermes n'y touche qu'à ses propres rendez-vous, reconnus par leur identifiant.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.sax.saxutils import escape

import httpx

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.quotidien import connexions, ics
from backend.quotidien.connexions import ConnexionRefusee

logger = logging.getLogger("hermes_os.quotidien.agendas")
GENRE = "agendas"
PREFIXE = "hermes-os-"
PERIODE_S = 15 * 60.0
AVANT, APRES = timedelta(days=60), timedelta(days=400)
TAILLE_MAX = 20_000_000
_verrou = threading.RLock()
_passage = threading.Lock()
_cache: tuple[float, dict[str, Any]] = (-1.0, {})


def _fichier():
    return etat.chemin("config", "agendas.json")


def _lire() -> dict[str, Any]:
    global _cache
    try:
        date = _fichier().stat().st_mtime
        if date != _cache[0]:
            _cache = (date, json.loads(_fichier().read_text(encoding="utf-8")))
        return _cache[1]
    except (OSError, ValueError):
        return {}


def _ecrire(d: dict[str, Any]) -> None:
    ecrire_texte(_fichier(), json.dumps(d, ensure_ascii=False))


def _sources() -> dict[str, dict[str, Any]]:
    return connexions.lire(GENRE)


def _demander(s: dict[str, Any], methode: str, url: str, corps: str = "", entetes: dict[str, str] | None = None) -> httpx.Response:
    acces = (s["identifiant"], s["secret"]) if s.get("identifiant") else None
    # Une redirection vers un autre hôte ne reçoit pas le mot de passe : httpx retire l'en-tête.
    with httpx.Client(timeout=30.0, follow_redirects=methode in ("GET", "REPORT")) as client:
        r = client.request(methode, url, content=corps.encode() or None, headers=entetes or {}, auth=acces)
    if r.status_code in (401, 403):
        raise ConnexionRefusee("accès refusé : vérifie l'identifiant et le mot de passe d'application")
    if r.status_code >= 400 and not (methode == "DELETE" and r.status_code in (404, 410)):
        raise ConnexionRefusee(f"l'agenda a répondu {r.status_code}")
    if len(r.content) > TAILLE_MAX:
        raise ConnexionRefusee("cet agenda est trop gros")
    return r


def _rendez_vous(s: dict[str, Any]) -> list[dict[str, Any]]:
    maintenant = datetime.now(timezone.utc)
    du, au = maintenant - AVANT, maintenant + APRES
    if s["genre"] == "ics":
        texte = _demander(s, "GET", s["url"]).text
        if "BEGIN:VCALENDAR" not in texte:
            raise ConnexionRefusee("cette adresse ne mène pas à un agenda")
        return ics.lire(texte, du, au)
    import xml.etree.ElementTree as ET

    demande = (f'<?xml version="1.0" encoding="utf-8"?><C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><D:prop><C:calendar-data/>'
               f'</D:prop><C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT"><C:time-range start="{escape(f"{du:%Y%m%dT%H%M%SZ}")}" '
               f'end="{escape(f"{au:%Y%m%dT%H%M%SZ}")}"/></C:comp-filter></C:comp-filter></C:filter></C:calendar-query>')
    r = _demander(s, "REPORT", s["url"], demande, {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
    if "<!DOCTYPE" in r.text or "<!ENTITY" in r.text:
        raise ConnexionRefusee("réponse d'agenda inattendue")
    try:
        blocs = [e.text or "" for e in ET.fromstring(r.content).iter("{urn:ietf:params:xml:ns:caldav}calendar-data")]
    except ET.ParseError as exc:
        raise ConnexionRefusee("cette adresse ne mène pas à un agenda CalDAV") from exc
    return [e for b in blocs for e in ics.lire(b, du, au)]


def ajouter(nom: str, genre: str, url: str, identifiant: str = "", secret: str = "", ecrire_ici: bool = False, foyer: bool = False) -> dict[str, Any]:
    """Essaie l'agenda avant de le garder : une connexion enregistrée est une connexion qui a marché."""
    if genre not in ("ics", "caldav"):
        raise ConnexionRefusee("genre : ics ou caldav")
    if genre == "caldav" and not (identifiant and secret):
        raise ConnexionRefusee("un agenda CalDAV demande un identifiant et un mot de passe d'application")
    s = {"nom": nom.strip()[:60] or "Agenda", "genre": genre, "url": connexions.adresse(url), "identifiant": identifiant.strip(), "secret": secret,
         "ecrire": bool(ecrire_ici and genre == "caldav"), "foyer": bool(foyer)}
    try:
        lus = _rendez_vous(s)
    except httpx.HTTPError as exc:
        raise ConnexionRefusee("l'agenda n'a pas répondu") from exc
    ident = uuid.uuid4().hex[:8]
    with _verrou:
        autres = {k: {**v, "ecrire": v["ecrire"] and not s["ecrire"]} for k, v in _sources().items()}
        connexions.ecrire(GENRE, {**autres, ident: s})
        d = dict(_lire())
        _ecrire({**d, "sources": {**d.get("sources", {}), ident: {"le": time.time(), "erreur": "", "rendez_vous": lus}}})
    return vue()


def retirer(ident: str) -> dict[str, Any]:
    with _verrou:
        restantes = {k: v for k, v in _sources().items() if k != ident}
        connexions.ecrire(GENRE, restantes or None)
        d = dict(_lire())
        d["sources"] = {k: v for k, v in d.get("sources", {}).items() if k != ident}
        d["pousses"] = {k: v for k, v in d.get("pousses", {}).items() if v["source"] != ident}
        _ecrire(d)
    return vue()


def vue() -> dict[str, Any]:
    """Sans l'adresse ni le mot de passe : l'adresse secrète d'un abonnement vaut un mot de passe."""
    lus = _lire().get("sources", {})
    return {"agendas": [{"id": k, "nom": s["nom"], "genre": s["genre"], "ecrire": s["ecrire"], "foyer": bool(s.get("foyer")), "le": lus.get(k, {}).get("le"),
                         "erreur": lus.get(k, {}).get("erreur", ""), "rendez_vous": len(lus.get(k, {}).get("rendez_vous", []))}
                        for k, s in _sources().items()]}


def entre(debut: float, fin: float) -> list[dict[str, Any]]:
    """Les rendez-vous extérieurs, au format du carnet. Ceux que Hermes a déposés n'y reviennent pas en double."""
    sources = _sources()
    return [{"id": f"ext:{k}:{e['uid']}:{int(e['debut'])}", "titre": e["titre"], "debut": e["debut"], "agenda": sources[k]["nom"], "entier": e["entier"],
             "fin": e.get("fin"), "foyer": bool(sources[k].get("foyer"))}
            for k, v in _lire().get("sources", {}).items() if k in sources
            for e in v.get("rendez_vous", []) if debut <= e["debut"] < fin and not e["uid"].startswith(PREFIXE)]


#: Le dernier rendez-vous extérieur changé, tel qu'il était : `(source, adresse, texte)`.
_avant: list[tuple[str, str, str]] = []
_DAV, _CAL = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"


def changer(ident: str, debut: datetime | None) -> None:
    """Déplacer (`debut`) ou annuler (`None`) un rendez-vous pris ailleurs, à la demande de l'opérateur."""
    import xml.etree.ElementTree as ET

    _, source, reste = ident.split(":", 2)
    uid = reste.rsplit(":", 1)[0]
    s = _sources().get(source)
    if s is None:
        raise ConnexionRefusee("cet agenda n'est plus relié")
    if s["genre"] != "caldav" or not s["ecrire"]:
        raise ConnexionRefusee(f"l'agenda « {s['nom']} » est relié en lecture seule : ouvre-le en écriture dans Quotidien")
    demande = (f'<?xml version="1.0" encoding="utf-8"?><C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><D:prop><D:getetag/><C:calendar-data/>'
               f'</D:prop><C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT"><C:prop-filter name="UID"><C:text-match collation="i;octet">'
               f'{escape(uid)}</C:text-match></C:prop-filter></C:comp-filter></C:comp-filter></C:filter></C:calendar-query>')
    try:
        r = _demander(s, "REPORT", s["url"], demande, {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
        if "<!DOCTYPE" in r.text or "<!ENTITY" in r.text:
            raise ConnexionRefusee("réponse d'agenda inattendue")
        # `text-match` cherche un morceau : l'identifiant exact se vérifie ici.
        trouves = [(x.findtext(f"{_DAV}href") or "", next((e.text or "" for e in x.iter(f"{_DAV}getetag")), ""), next((e.text or "" for e in x.iter(f"{_CAL}calendar-data")), ""))
                   for x in ET.fromstring(r.content).iter(f"{_DAV}response")]
        trouves = [t for t in trouves if t[0] and re.search(rf"^UID:{re.escape(uid)}\s*$", re.sub(r"\r?\n[ \t]", "", t[2]), re.M)]
        if len(trouves) != 1:
            raise ConnexionRefusee("je ne retrouve pas ce rendez-vous dans l'agenda : rien n'est changé")
        href, etag, texte = trouves[0]
        if re.search(r"^(RRULE|RDATE|RECURRENCE-ID)", texte, re.M):
            raise ConnexionRefusee("ce rendez-vous se répète : change-le dans ton agenda, je toucherais toute la série")
        url = urljoin(s["url"], href)
        if urlsplit(url)[:2] != urlsplit(s["url"])[:2]:
            raise ConnexionRefusee("réponse d'agenda inattendue")
        # Changé entre-temps sur le téléphone : le serveur refuse, rien n'est écrasé.
        entetes = {"If-Match": etag} if etag else {}
        if debut is None:
            _demander(s, "DELETE", url, "", entetes)
        else:
            _demander(s, "PUT", url, ics.deplacer(texte, debut), {**entetes, "Content-Type": "text/calendar; charset=utf-8"})
    except ET.ParseError as exc:
        raise ConnexionRefusee("réponse d'agenda inattendue") from exc
    except ValueError as exc:
        if isinstance(exc, ConnexionRefusee):
            raise
        raise ConnexionRefusee("je ne sais pas déplacer celui-là (répétition ou journée entière) : change-le dans ton agenda") from exc
    except (httpx.HTTPError, OSError) as exc:
        raise ConnexionRefusee("l'agenda n'a pas répondu") from exc
    _avant[:] = [(source, url, texte)]
    synchroniser()


def retablir() -> str:
    """Le dernier changement fait dans un agenda extérieur, défait."""
    if not _avant:
        raise ConnexionRefusee("je n'ai rien changé récemment dans ton agenda")
    source, url, texte = _avant[0]
    if (s := _sources().get(source)) is None:
        raise ConnexionRefusee("cet agenda n'est plus relié")
    try:
        _demander(s, "PUT", url, texte, {"Content-Type": "text/calendar; charset=utf-8"})
    except (httpx.HTTPError, OSError) as exc:
        raise ConnexionRefusee("l'agenda n'a pas répondu") from exc
    _avant.clear()
    synchroniser()
    titre = re.search(r"^SUMMARY[^:]*:(.*)$", texte, re.M)
    return titre[1].strip()[:200] if titre else "rendez-vous"


def ouvrir_en_ecriture(ident: str, ecrire: bool) -> dict[str, Any]:
    """Un agenda déjà relié reçoit, ou non, les rendez-vous de Hermes. Un seul à la fois."""
    sources = _sources()
    if ident not in sources:
        raise KeyError(ident)
    if ecrire and sources[ident]["genre"] != "caldav":
        raise ConnexionRefusee("une adresse iCal se lit seulement : relie cet agenda en CalDAV")
    connexions.ecrire(GENRE, {k: {**s, "ecrire": ecrire if k == ident else s["ecrire"] and not ecrire} for k, s in sources.items()})
    return synchroniser()


def _deposer(ident: str, s: dict[str, Any], pousses: dict[str, Any]) -> None:
    from backend.jarvis.carnet import carnet

    voulus = {e["id"]: e for e in list(carnet().d["agenda"]) if e["debut"] > time.time() - 86400}
    base = s["url"].rstrip("/") + "/"
    for eid, e in voulus.items():
        empreinte = f"{e['titre']}|{e['debut']}"
        if pousses.get(eid, {}).get("empreinte") == empreinte:
            continue
        _demander(s, "PUT", urljoin(base, f"{PREFIXE}{eid}.ics"), ics.ecrire(PREFIXE + eid, e["titre"], e["debut"]), {"Content-Type": "text/calendar; charset=utf-8"})
        pousses[eid] = {"source": ident, "empreinte": empreinte, "debut": e["debut"]}
    presents = {e["id"] for e in carnet().d["agenda"]}
    for eid in [k for k, v in pousses.items() if v["source"] == ident and k not in presents]:
        # Un rendez-vous passé sort du carnet sans avoir été retiré par quelqu'un : il reste dans l'agenda.
        if pousses[eid]["debut"] > time.time():
            _demander(s, "DELETE", urljoin(base, f"{PREFIXE}{eid}.ics"))
        del pousses[eid]


def synchroniser() -> dict[str, Any]:
    if not _passage.acquire(blocking=False):
        return vue()
    try:
        for ident, s in _sources().items():
            erreur, lus = "", None
            pousses = dict(_lire().get("pousses", {}))
            try:
                if s["ecrire"]:
                    _deposer(ident, s, pousses)
                lus = _rendez_vous(s)
            except ConnexionRefusee as exc:
                erreur = str(exc)
            except (httpx.HTTPError, OSError):
                erreur = "l'agenda n'a pas répondu"
            with _verrou:
                if ident not in _sources():
                    continue
                d = dict(_lire())
                ancien = d.get("sources", {}).get(ident, {})
                # En panne, la dernière lecture reste affichée, avec sa date et la raison.
                neuf = {**ancien, "erreur": erreur} if lus is None else {"le": time.time(), "erreur": "", "rendez_vous": lus}
                _ecrire({**d, "sources": {**d.get("sources", {}), ident: neuf}, "pousses": pousses})
    finally:
        _passage.release()
    return vue()


async def boucle() -> None:
    while True:
        try:
            if _sources():
                await asyncio.to_thread(synchroniser)
        except Exception:  # noqa: BLE001 — un agenda en panne n'arrête pas les suivants, ni la boucle
            logger.warning("agendas non synchronisés", exc_info=True)
        await asyncio.sleep(PERIODE_S)
