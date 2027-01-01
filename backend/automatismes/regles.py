"""Les règles « quand… alors… » : ce qu'elles peuvent dire, et leur rangement.

Une règle relie un événement déjà publié à un geste déjà existant. Rien ici ne raisonne et aucun geste n'est nouveau :
un travail qui demande de réfléchir reste une routine de l'agent, que la règle peut seulement déclencher. Seul l'écran
crée une règle ; aucun outil n'est exposé à l'agent, qui pourrait sinon s'ouvrir une voie que personne n'a relue."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Optional

from backend.core import etat

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
PASSAGES_GARDES = 100
REGLES_MAX = 40


class RegleRefusee(ValueError):
    """Dit à l'opérateur tel quel."""


def _fin_de_file(p: dict[str, Any]) -> bool:
    return int(p.get("en_attente") or 0) == 0


def _vers(statut: str) -> Callable[[dict[str, Any]], bool]:
    return lambda p: str(p.get("vers") or "") == statut


#: identifiant → (phrase de l'écran, événements écoutés, condition, champ qui nomme le sujet).
DECLENCHEURS: dict[str, tuple[str, tuple[str, ...], Callable[[dict[str, Any]], bool], str]] = {
    "rendu_termine": ("un rendu du Studio est terminé", ("studio.rendu.termine",), lambda p: True, "identifiant"),
    "rendu_echoue": ("un rendu du Studio échoue", ("studio.rendu.echoue",), lambda p: True, "identifiant"),
    "file_terminee": ("la file du Studio est terminée", ("studio.rendu.termine", "studio.rendu.echoue"), _fin_de_file, "identifiant"),
    "travail_termine": ("un travail de l'Atelier est terminé", ("factory.travail.transition",), _vers("COMPLETED"), "titre"),
    "travail_arrete": ("un travail de l'Atelier s'arrête", ("factory.travail.transition",), _vers("BLOCKED"), "titre"),
    "mission_terminee": ("une mission de l'agent est terminée", ("mission.completed",), lambda p: True, "objectif"),
    "banc_termine": ("un banc de modèle est terminé", ("benchmark.completed", "banc.mesure.completed"), lambda p: True, "model"),
    "accord_attendu": ("Hermes attend un accord", ("validation.request", "approval.requested"), lambda p: True, "action_type"),
    "ecran_degrade": ("un écran s'est dégradé", ("ecrans.audit.pire",), lambda p: True, "premier"),
    "mail_recu": ("un mail arrive", ("courriels.recu",), lambda p: True, "sujet"),
    "mail_a_repondre": ("un mail attend une réponse", ("courriels.recu",), lambda p: bool(p.get("a_repondre")), "sujet"),
    "signal": ("un service m'envoie un signal", ("automatismes.signal",), lambda p: True, "sujet"),
    "horaire": ("il est une heure donnée", (), lambda p: False, ""),
}

#: identifiant → (phrase de l'écran, réglage attendu : `texte`, `routine` ou rien).
GESTES: dict[str, tuple[str, str]] = {
    "telephone": ("prévenir le téléphone", "texte"),
    "jarvis": ("le faire dire par Hermes", "texte"),
    "telegram": ("envoyer un message Telegram", "texte"),
    "planche": ("envoyer la planche des rendus sur Telegram", ""),
    "routine": ("lancer une routine de l'agent", "routine"),
}

_verrou = threading.Lock()


def _fichier():
    return etat.chemin("automatismes", "regles.json")


def _lire() -> dict[str, Any]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"regles": [], "passages": []}
    return {"regles": d.get("regles") or [], "passages": d.get("passages") or []}


def _ecrire(d: dict[str, Any]) -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    tampon = f.with_suffix(".tmp")
    tampon.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tampon.replace(f)


def lister() -> list[dict[str, Any]]:
    d = _lire()
    dernier: dict[str, dict[str, Any]] = {}
    for p in d["passages"]:
        dernier[p["regle"]] = p
    return [{**r, "phrase": phrase(r), "dernier": dernier.get(r["id"])} for r in d["regles"]]


def passages(limite: int = 20) -> list[dict[str, Any]]:
    return list(reversed(_lire()["passages"]))[:limite]


def phrase(r: dict[str, Any]) -> str:
    """La règle dite en une phrase : c'est elle que l'écran montre, et elle seule."""
    if r["quand"] == "horaire":
        jours = r.get("jours") or []
        quand = f"À {r['heure'].replace(':', ' h ')}, " + ("tous les jours" if len(jours) in (0, 7) else "le " + " et le ".join(
            [", le ".join(JOURS[j] for j in jours[:-1]), JOURS[jours[-1]]] if len(jours) > 1 else [JOURS[jours[0]]]))
    else:
        quand = f"Quand {DECLENCHEURS[r['quand']][0]}"
        if r.get("contient"):
            quand += f" (nom contenant « {r['contient']} »)"
    alors = GESTES[r["alors"]][0]
    if r["alors"] == "routine" and r.get("nom_routine"):
        alors = f"lancer la routine « {r['nom_routine']} »"
    return f"{quand}, {alors}."


def valider(v: dict[str, Any]) -> dict[str, Any]:
    quand, alors = str(v.get("quand") or ""), str(v.get("alors") or "")
    if quand not in DECLENCHEURS:
        raise RegleRefusee("choisis ce qui déclenche la règle")
    if alors not in GESTES:
        raise RegleRefusee("choisis ce que Hermes doit faire")
    r: dict[str, Any] = {"quand": quand, "alors": alors, "texte": str(v.get("texte") or "").strip()[:300], "active": bool(v.get("active", True))}
    if quand == "horaire":
        heure = str(v.get("heure") or "")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", heure):
            raise RegleRefusee("une heure comme 18:30 est attendue")
        jours = sorted({int(j) for j in v.get("jours") or [] if str(j).isdigit() and 0 <= int(j) <= 6})
        r |= {"heure": heure, "jours": jours}
    else:
        r["contient"] = str(v.get("contient") or "").strip()[:80]
    if quand == "horaire" and alors in ("telephone", "jarvis", "telegram") and not r["texte"]:
        raise RegleRefusee("écris le message à envoyer")
    if alors == "routine":
        from backend.services import routines_agent

        job = routines_agent.routines_du_disque().get(str(v.get("routine") or ""))
        if job is None:
            raise RegleRefusee("choisis la routine à lancer")
        r |= {"routine": str(v["routine"]), "nom_routine": str(job.get("name") or v["routine"])[:80]}
    return r


def enregistrer(v: dict[str, Any], id_: Optional[str] = None) -> dict[str, Any]:
    r = valider(v)
    with _verrou:
        d = _lire()
        if id_ is None:
            if len(d["regles"]) >= REGLES_MAX:
                raise RegleRefusee(f"{REGLES_MAX} règles au plus : retires-en une d'abord")
            r |= {"id": uuid.uuid4().hex[:10], "cree_le": time.time()}
            d["regles"].append(r)
        else:
            ancienne = next((x for x in d["regles"] if x["id"] == id_), None)
            if ancienne is None:
                raise KeyError(id_)
            r |= {"id": id_, "cree_le": ancienne["cree_le"]}
            d["regles"][d["regles"].index(ancienne)] = r
        _ecrire(d)
    return {**r, "phrase": phrase(r)}


def basculer(id_: str, active: bool) -> dict[str, Any]:
    with _verrou:
        d = _lire()
        r = next((x for x in d["regles"] if x["id"] == id_), None)
        if r is None:
            raise KeyError(id_)
        r["active"] = active
        _ecrire(d)
    return {**r, "phrase": phrase(r)}


def retirer(id_: str) -> None:
    with _verrou:
        d = _lire()
        if not any(x["id"] == id_ for x in d["regles"]):
            raise KeyError(id_)
        d["regles"] = [x for x in d["regles"] if x["id"] != id_]
        _ecrire(d)


def ecoute(*quand: str) -> bool:
    """Une règle active attend-elle l'un de ces déclencheurs ? Sans elle, rien n'est surveillé pour rien."""
    return any(r["active"] and r["quand"] in quand for r in _lire()["regles"])


def consigner(regle: str, sujet: str, fait: bool, detail: str, maintenant: Optional[float] = None) -> None:
    with _verrou:
        d = _lire()
        d["passages"] = [*d["passages"], {"regle": regle, "le": maintenant if maintenant is not None else time.time(),
                                          "sujet": sujet[:120], "fait": fait, "detail": detail[:300]}][-PASSAGES_GARDES:]
        _ecrire(d)


def concernees(evenement: str, charge: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Les règles actives que cet événement déclenche, avec le nom de ce qui l'a causé."""
    sortie = []
    for r in _lire()["regles"]:
        _, sujets, condition, champ = DECLENCHEURS[r["quand"]]
        if not r["active"] or evenement not in sujets or not condition(charge):
            continue
        sujet = str(charge.get(champ) or "")
        if r.get("contient") and r["contient"].lower() not in sujet.lower():
            continue
        sortie.append((r, sujet))
    return sortie


def a_l_heure(t: datetime) -> list[dict[str, Any]]:
    return [r for r in _lire()["regles"] if r["active"] and r["quand"] == "horaire" and r["heure"] == t.strftime("%H:%M")
            and (not r["jours"] or t.weekday() in r["jours"])]
