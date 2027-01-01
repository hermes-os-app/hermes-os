"""Les quatre repas de chaque jour : poser, déplacer, verrouiller, et tenir la liste de courses d'accord avec eux."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Any, Optional

from backend.jarvis.carnet import Carnet, carnet
from backend.quotidien import courses, quantites as Q
from backend.quotidien.saisie import SaisieRefusee

MOMENTS = ("matin", "midi", "gouter", "diner")
NOMS = {"matin": "petit-déjeuner", "midi": "déjeuner", "gouter": "goûter", "diner": "dîner"}
_DITS = {"matin": "matin", "petit dejeuner": "matin", "petit-dejeuner": "matin", "dejeuner": "midi", "midi": "midi", "gouter": "gouter",
         "quatre heures": "gouter", "soir": "diner", "diner": "diner", "souper": "diner", "": "diner"}
DEHORS = "Pas à la maison"
SEMAINES_GARDEES = 12


def jour_de(dit: str, aujourd_hui: Optional[date] = None) -> date:
    """« 2026-12-31 », « jeudi », « demain ». Un jour nommé est le prochain, aujourd'hui compris."""
    a, t = aujourd_hui or date.today(), Q.plat(str(dit or "")).strip()
    if t in ("", "aujourd'hui", "aujourd hui", "ce soir", "ce midi"):
        return a
    if t in ("demain", "apres-demain", "apres demain"):
        return a + timedelta(days=1 if t == "demain" else 2)
    noms = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    if (nom := t.split(" ")[0]) in noms:
        return a + timedelta(days=(noms.index(nom) - a.weekday()) % 7 + (7 if "prochain" in t and noms.index(nom) == a.weekday() else 0))
    try:
        return date.fromisoformat(t)
    except ValueError as exc:
        raise SaisieRefusee("jour illisible") from exc


def moment_de(dit: str) -> str:
    m = _DITS.get(Q.plat(str(dit or "")).strip())
    if m is None:
        raise SaisieRefusee("quel repas ? matin, midi, goûter ou dîner")
    return m


def trouver(c: Carnet, jour: str, moment: str) -> Optional[dict[str, Any]]:
    return next((r for r in c.d["repas"] if r["jour"] == jour and r["moment"] == moment), None)


def _connu(c: Carnet, plat: str) -> dict[str, Any]:
    """Un plat déjà fait ou gardé en favori revient avec ses ingrédients."""
    voulu = Q.cle(plat)
    for r in [*c.d["favoris"], *sorted(c.d["repas"], key=lambda r: -r.get("pose_le", 0))]:
        if voulu and Q.cle(r["plat"]) == voulu and r.get("ingredients"):
            return {k: r[k] for k in ("minutes", "conseil", "ingredients", "etapes", "personnes") if r.get(k)}
    return {}


def _poser(c: Carnet, jour: str, moment: str, plat: str, **autres: Any) -> Optional[dict[str, Any]]:
    """Sous le verrou, sans écrire. Un plat vide libère la case."""
    ancien = trouver(c, jour, moment)
    if ancien is not None:
        courses.delier(c, ancien["id"])
        c.d["repas"].remove(ancien)
    if not plat.strip():
        return None
    autres.setdefault("ingredients", [])
    r = {"id": f"{jour}:{moment}", "jour": jour, "moment": moment, "plat": plat.strip()[:120], "pose_le": time.time(), **autres}
    c.d["repas"].append(r)
    r["au_placard"] = courses.lier(c, r["id"], r["ingredients"]) if jour >= date.today().isoformat() else []
    limite = (date.today() - timedelta(weeks=SEMAINES_GARDEES)).isoformat()
    c.d["repas"] = [x for x in c.d["repas"] if x["jour"] >= limite]
    return r


def poser(jour: str, plat: str, moment: str = "diner", **autres: Any) -> dict[str, Any]:
    c, j, m = carnet(), jour_de(jour).isoformat() if jour else "", moment_de(moment)
    if not j:
        raise SaisieRefusee("jour illisible")
    with c._verrou:
        if (v := trouver(c, j, m)) and v.get("verrou") and v["plat"] != plat.strip():
            raise SaisieRefusee(f"ce {NOMS[m]} est verrouillé : {v['plat']}")
        if Q.plat(plat).strip() in ("dehors", "restaurant", "pas a la maison", "pas la"):
            autres, plat = {"dehors": True}, DEHORS
        elif not autres.get("ingredients"):
            autres = {**_connu(c, plat), **{k: v for k, v in autres.items() if v}}
        r = _poser(c, j, m, plat, **autres)
        c._ecrire()
        return dict(r or {})


def changer(jour: str, moment: str, valeurs: dict[str, Any]) -> dict[str, Any]:
    """`verrou`, `personnes` (les quantités suivent), `favori`, `repeter` (la même case des jours suivants de la semaine, si elle est vide)."""
    c, j, m = carnet(), jour_de(jour).isoformat(), moment_de(moment)
    with c._verrou:
        r = trouver(c, j, m)
        if r is None:
            raise SaisieRefusee("rien n'est prévu dans cette case")
        if "verrou" in valeurs:
            r["verrou"] = bool(valeurs["verrou"])
        if (n := valeurs.get("personnes")) is not None:
            if isinstance(n, bool) or not isinstance(n, int) or not 0 < n < 50:
                raise SaisieRefusee("entre 1 et 49 personnes")
            avant = r.get("personnes") or int(c.d.get("foyer", {}).get("personnes") or 2)
            r["personnes"] = n
            r["ingredients"] = [{**i, "quantite": Q.multiplier(i.get("quantite", ""), n / avant),
                                 "prix": round(i["prix"] * n / avant, 2) if i.get("prix") else None} for i in r["ingredients"]]
            courses.delier(c, r["id"])
            r["au_placard"] = courses.lier(c, r["id"], r["ingredients"])
        if "favori" in valeurs:
            c.d["favoris"] = [f for f in c.d["favoris"] if Q.cle(f["plat"]) != Q.cle(r["plat"])]
            if valeurs["favori"]:
                c.d["favoris"].append({"id": f"favori-{r['id']}-{int(time.time())}", **{k: r.get(k) for k in ("plat", "minutes", "conseil", "ingredients", "etapes", "personnes")}})
        if valeurs.get("repeter"):
            depart = date.fromisoformat(j)
            for i in range(1, 7 - depart.weekday()):
                suivant = (depart + timedelta(days=i)).isoformat()
                if trouver(c, suivant, m) is None:
                    _poser(c, suivant, m, r["plat"], **{k: r[k] for k in ("minutes", "conseil", "ingredients", "etapes", "personnes", "dehors") if r.get(k)})
        c._ecrire()
        return dict(r)


def cases_vides(lundi: date, c: Optional[Carnet] = None) -> list[tuple[str, str]]:
    """Ce qu'un menu peut remplir : à partir de maintenant, sans toucher à une case remplie ni à une habitude."""
    c = c or carnet()
    foyer, vides = c.d.get("foyer", {}), []
    heure = datetime.now().hour
    for i in range(7):
        j = lundi + timedelta(days=i)
        for m, passe in zip(MOMENTS, (10, 14, 17, 21)):
            if j < date.today() or (j == date.today() and heure >= passe):
                continue
            if trouver(c, j.isoformat(), m) is None and not str(foyer.get(f"habitude_{m}") or "").strip():
                vides.append((j.isoformat(), m))
    return vides
