"""Lire et modifier la semaine du foyer. Aucun modèle ici."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

from backend.jarvis.carnet import Carnet, carnet
from backend.quotidien import courses, repas
from backend.quotidien.saisie import SaisieRefusee

#: Aucune valeur personnelle dans le dépôt : l'opérateur remplit la sienne à l'écran.
#: Valeurs neutres. Celles de l'opérateur se saisissent à l'écran et restent dans l'état local, jamais dans le dépôt.
FOYER = {"personnes": 2, "budget_min": 50, "budget_max": 90, "minutes_semaine": 30, "minutes_weekend": 60,
         "gouts": "", "a_eviter": "", "magasin": "",
         "habitude_matin": "", "habitude_gouter": "", "prix_en_ligne": True}
JOURS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")


def lundi_de(semaine: str = "", aujourd_hui: Optional[date] = None) -> date:
    """`2026-W53`, ou la semaine en cours."""
    if not semaine:
        j = aujourd_hui or date.today()
        return j - timedelta(days=j.weekday())
    m = re.fullmatch(r"(\d{4})-W(\d{2})", semaine)
    try:
        return date.fromisocalendar(int(m[1]), int(m[2]), 1)  # type: ignore[index]
    except (TypeError, ValueError) as exc:
        raise SaisieRefusee(f"semaine inconnue : {semaine}") from exc


def cle_de(lundi: date) -> str:
    a, s, _ = lundi.isocalendar()
    return f"{a}-W{s:02d}"


def reglages(c: Optional[Carnet] = None) -> dict[str, Any]:
    return {**FOYER, **(c or carnet()).d.get("foyer", {})}


def regler(valeurs: dict[str, Any]) -> dict[str, Any]:
    c = carnet()
    propres = {}
    for cle, v in valeurs.items():
        if cle not in FOYER:
            raise SaisieRefusee(f"réglage inconnu : {cle}")
        if isinstance(FOYER[cle], bool):
            v = bool(v)
        elif isinstance(FOYER[cle], int):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 1000:
                raise SaisieRefusee("un nombre entre 1 et 999 est attendu")
            v = int(v)
        propres[cle] = v if isinstance(v, int) else str(v).strip()[:300]
    futur = {**reglages(c), **propres}
    if futur["budget_min"] > futur["budget_max"]:
        raise SaisieRefusee("le budget minimum dépasse le maximum")
    with c._verrou:
        c.d["foyer"] = {**c.d.get("foyer", {}), **propres}
        c._ecrire()
    return reglages(c)


def _habitude(foyer: dict[str, Any], moment: str) -> Optional[dict[str, Any]]:
    """Un petit-déjeuner ou un goûter qui se répète remplit sa case sans s'écrire sept fois."""
    plat = str(foyer.get(f"habitude_{moment}") or "").strip()
    return {"id": "", "plat": plat, "habitude": True, "ingredients": []} if plat else None


def lire(semaine: str = "") -> dict[str, Any]:
    c = carnet()
    lundi = lundi_de(semaine)
    poses = {(r["jour"], r["moment"]): r for r in c.d["repas"]}
    foyer = reglages(c)
    jours = []
    for i in range(7):
        j = lundi + timedelta(days=i)
        debut = datetime(j.year, j.month, j.day)
        evenements = c.evenements(debut.timestamp(), (debut + timedelta(days=1)).timestamp())
        jours.append({
            "date": j.isoformat(), "nom": JOURS[i],
            "evenements": sorted(({"id": e["id"], "titre": e["titre"], "debut": e["debut"], "agenda": e.get("agenda", ""), "entier": bool(e.get("entier")),
                                   "partage": "agenda" not in e or bool(e.get("foyer"))}
                                  for e in evenements),
                                 key=lambda e: e["debut"]),
            "anniversaires": [a["nom"] for a in c.anniversaires_du(debut)],
            # `repas` reste le dîner : l'application du téléphone d'un proche et Jarvis le lisent ainsi.
            "repas": poses.get((j.isoformat(), "diner")),
            "moments": {m: poses.get((j.isoformat(), m)) or _habitude(foyer, m) for m in repas.MOMENTS}})
    return {"semaine": cle_de(lundi), "precedente": cle_de(lundi - timedelta(days=7)),
            "suivante": cle_de(lundi + timedelta(days=7)), "jours": jours,
            "courses": courses.vue(c), "placard": courses.placard(c), "favoris": c.d["favoris"],
            "rappels": [{"id": x["id"], "texte": x["texte"], "echeance": x["echeance"], "repete": x.get("repete", "")} for x in c.rappels("rappel")],
            "reglages": foyer}


def resume(semaine: str = "") -> dict[str, Any]:
    """La semaine en peu de mots, pour le chat : la page entière porte trois prix et une photo par article."""
    d = lire(semaine)
    return {"semaine": d["semaine"], "reglages": d["reglages"],
            "jours": [{"date": j["date"], "nom": j["nom"], "anniversaires": j["anniversaires"],
                       "evenements": [{"titre": e["titre"], "a": "" if e["entier"] else datetime.fromtimestamp(e["debut"]).strftime("%H:%M")} for e in j["evenements"]],
                       "repas": {m: r["plat"] + (" (verrouillé)" if r.get("verrou") else "") for m, r in j["moments"].items() if r}} for j in d["jours"]],
            "courses": [f"{a['texte']} {a['quantite']}".strip() + (" (pris)" if a["fait"] else "") for r in d["courses"]["rayons"] for a in r["articles"]],
            "prix": [{k: e[k] for k in ("nom", "total", "releves", "estimes", "sans_prix")} for e in d["courses"]["enseignes"]],
            "placard": [f"{p['texte']} {p.get('quantite', '')}".strip() + (f" (avant le {p['limite']})" if p.get("limite") else "") for p in d["placard"]],
            "rappels": [{"texte": r["texte"], "le": datetime.fromtimestamp(r["echeance"]).isoformat(timespec="minutes")} for r in d["rappels"]]}


def pour_le_foyer(semaine: str = "") -> dict[str, Any]:
    """Une liste de ce qui se partage, pas une liste de ce qui se cache : un champ ajouté demain à `lire` reste chez soi."""
    d = lire(semaine)
    jours = [{"date": j["date"], "nom": j["nom"], "anniversaires": j["anniversaires"], "repas": j["repas"] and {"plat": j["repas"]["plat"]},
              "moments": {m: r["plat"] for m, r in j["moments"].items() if r},
              "evenements": [{k: e[k] for k in ("id", "titre", "debut", "entier")} for e in j["evenements"] if e["partage"]]} for j in d["jours"]]
    return {**{k: d[k] for k in ("semaine", "precedente", "suivante")}, "jours": jours,
            "rayons": [{"nom": r["nom"], "articles": [{k: a[k] for k in ("id", "texte", "quantite", "fait")} for a in r["articles"]]}
                       for r in d["courses"]["rayons"]]}


def ajouter_evenement(titre: str, debut: str) -> dict[str, Any]:
    titre = titre.strip()
    if not titre:
        raise SaisieRefusee("il manque un titre")
    try:
        quand = datetime.fromisoformat(debut).timestamp()
    except ValueError as exc:
        raise SaisieRefusee("date ou heure illisible") from exc
    from backend.quotidien import rendez_vous

    e = carnet().ajouter_evenement(titre[:120], quand)
    pris = [x["titre"] for x in rendez_vous.conflits(quand, sauf=e["id"])]
    return {**e, "chevauche": pris} if pris else e
