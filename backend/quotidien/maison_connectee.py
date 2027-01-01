"""Lumières, prises, volets, chauffage et capteurs, par Home Assistant.

Hermes n'y voit et n'y touche que ce qui se défait d'un geste : ni serrure, ni alarme, ni portail (`garage`, `gate`, `door`). Ces appareils
n'apparaissent pas, au lieu d'apparaître refusés.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional

import httpx

from backend.quotidien import connexions
from backend.quotidien.connexions import ConnexionRefusee

GENRE = "maison"
DELAI_S = 8.0
#: domaine → {geste : (service, champ de la valeur)}
GESTES: dict[str, dict[str, tuple[str, str]]] = {
    "light": {"allumer": ("turn_on", ""), "eteindre": ("turn_off", ""), "regler": ("turn_on", "brightness_pct")},
    "switch": {"allumer": ("turn_on", ""), "eteindre": ("turn_off", "")},
    "fan": {"allumer": ("turn_on", ""), "eteindre": ("turn_off", "")},
    "cover": {"ouvrir": ("open_cover", ""), "fermer": ("close_cover", ""), "regler": ("set_cover_position", "position")},
    "climate": {"regler": ("set_temperature", "temperature")},
    "scene": {"allumer": ("turn_on", "")},
}
BORNES = {"light": (0.0, 100.0), "cover": (0.0, 100.0), "climate": (5.0, 28.0)}
_CAPTEURS = {"temperature", "humidity", "power", "energy", "battery", "motion", "door", "window", "carbon_dioxide"}
_ACCES = {"garage", "gate", "door"}


def _plat(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")).strip()


def reliee() -> bool:
    return bool(connexions.lire(GENRE))


async def _appeler(methode: str, chemin: str, corps: Optional[dict[str, Any]] = None, *, acces: Optional[dict[str, Any]] = None) -> Any:
    c = acces or connexions.lire(GENRE)
    if not c:
        raise ConnexionRefusee("aucune maison reliée")
    try:
        async with httpx.AsyncClient(timeout=DELAI_S, headers={"Authorization": f"Bearer {c['secret']}"}) as client:
            r = await client.request(methode, c["url"].rstrip("/") + chemin, json=corps)
    except httpx.HTTPError as exc:
        raise ConnexionRefusee("Home Assistant ne répond pas") from exc
    if r.status_code in (401, 403):
        raise ConnexionRefusee("Home Assistant refuse ce jeton")
    if r.status_code >= 400:
        raise ConnexionRefusee(f"Home Assistant a répondu {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise ConnexionRefusee("cette adresse ne mène pas à Home Assistant") from exc


async def relier(url: str, secret: str) -> dict[str, Any]:
    c = {"url": connexions.adresse(url, local=True), "secret": secret.strip()}
    if not c["secret"]:
        raise ConnexionRefusee("il manque le jeton (Home Assistant, ton profil, « Jetons d'accès longue durée »)")
    await _appeler("GET", "/api/config", acces=c)
    connexions.ecrire(GENRE, c)
    return await etat()


def delier() -> None:
    connexions.ecrire(GENRE, None)


def _appareil(e: dict[str, Any]) -> Optional[dict[str, Any]]:
    ident = str(e.get("entity_id") or "")
    domaine, a = ident.split(".")[0], e.get("attributes") or {}
    genre = str(a.get("device_class") or "")
    if domaine == "cover" and genre in _ACCES:
        return None
    if domaine not in GESTES and not (domaine in ("sensor", "binary_sensor") and genre in _CAPTEURS):
        return None
    valeur = {"light": round((a.get("brightness") or 0) / 2.55), "cover": a.get("current_position"), "climate": a.get("temperature")}.get(domaine)
    return {"id": ident, "nom": str(a.get("friendly_name") or ident), "domaine": domaine, "genre": genre, "etat": str(e.get("state") or ""), "valeur": valeur,
            "mesure": a.get("current_temperature") if domaine == "climate" else None, "unite": str(a.get("unit_of_measurement") or ""), "gestes": list(GESTES.get(domaine, {}))}


async def etat() -> dict[str, Any]:
    if not reliee():
        return {"reliee": False, "appareils": [], "erreur": ""}
    try:
        lus = await _appeler("GET", "/api/states")
    except ConnexionRefusee as exc:
        return {"reliee": True, "appareils": [], "erreur": str(exc)}
    appareils = [a for e in lus if isinstance(e, dict) and (a := _appareil(e))] if isinstance(lus, list) else []
    return {"reliee": True, "appareils": sorted(appareils, key=lambda a: (not a["gestes"], a["nom"].lower())), "erreur": ""}


async def agir(ident: str, geste: str, valeur: Any = None) -> dict[str, Any]:
    if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", ident):
        raise ConnexionRefusee("appareil inconnu")
    # Relu à chaque fois : c'est la liste filtrée qui dit ce qui se touche, pas le nom reçu.
    appareil = next((a for a in (await etat())["appareils"] if a["id"] == ident), None)
    if appareil is None or geste not in appareil["gestes"]:
        raise ConnexionRefusee("cet appareil est inconnu, ou ne fait pas ça")
    domaine = appareil["domaine"]
    service, champ = GESTES[domaine][geste]
    corps: dict[str, Any] = {"entity_id": ident}
    if champ:
        try:
            v = float(valeur)
        except (TypeError, ValueError) as exc:
            raise ConnexionRefusee("il manque la valeur") from exc
        bas, haut = BORNES[domaine]
        if not bas <= v <= haut:
            raise ConnexionRefusee(f"valeur entre {bas:.0f} et {haut:.0f}")
        corps[champ] = v if domaine == "climate" else round(v)
    await _appeler("POST", f"/api/services/{domaine}/{service}", corps)
    return appareil


_VERBES = ((r"\b(?:allume|rallume|mets en marche)\b", "allumer"), (r"\b(?:eteins|eteint|coupe)\b", "eteindre"), (r"\bouvre\b", "ouvrir"),
           (r"\bferme\b", "fermer"), (r"\b(?:mets|regle|baisse|monte)\b", "regler"))
_FAIT = {"allumer": "allumé", "eteindre": "éteint", "ouvrir": "ouvert", "fermer": "fermé", "regler": "réglé"}


async def dire(texte: str) -> Optional[str]:
    """La phrase de Jarvis, ou `None` si elle ne parle pas d'un appareil de la maison : c'est son nom, chez l'utilisateur, qui tranche."""
    if not reliee():
        return None
    plat = _plat(texte)
    geste = next((g for motif, g in _VERBES if re.search(motif, plat)), "")
    if not geste:
        return None
    vides = {"la", "le", "les", "l", "de", "du", "des", "a", "au", "dans", "lumiere", "lampe", "volet"}
    vus = []
    for a in (await etat())["appareils"]:
        mots = set(_plat(a["nom"]).split())
        propres = (mots - vides) or mots
        if geste in a["gestes"] and propres <= set(plat.split()):
            vus.append((len(propres), a))
    if not vus:
        return None
    poids = max(p for p, _ in vus)
    vises = [a for p, a in vus if p == poids]
    if len(vises) > 1:
        return "J'en vois plusieurs : " + ", ".join(a["nom"] for a in vises[:4]) + ". Lequel ?"
    nombre = re.search(r"\b(\d{1,3})\b", plat)
    if geste == "regler" and not nombre:
        return f"À combien, {vises[0]['nom']} ?"
    try:
        await agir(vises[0]["id"], geste, nombre[1] if nombre else None)
    except ConnexionRefusee as exc:
        return f"Ça n'a pas marché : {exc}."
    return f"{vises[0]['nom']}, {_FAIT[geste]}" + (f" à {nombre[1]}" if geste == "regler" and nombre else "") + "."
