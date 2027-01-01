"""Le rapport d'un travail — lu dans la base, jamais raconté par un modèle.

Reprise du rapport final du mode autonome (`AutonomousReport`), avec sa
règle : `succes` n'est pas une preuve. Un travail n'est un succès que s'il
est `COMPLETED` **et** que la vérification du disque ne le contredit pas
(`qualite != "contredite"`) ; la paire `succes` + `qualite` voyage toujours
ensemble.

Tout vient de l'état persisté (travail, transitions, interventions) : le
rapport peut donc se recalculer à tout moment, y compris après un
redémarrage, et ne diverge jamais de ce que l'onglet affiche. Les
« décisions » sont les transitions horodatées avec leur raison ; les
« leçons » sont déduites de faits (findings CHANGES, causes diagnostiquées,
blocages), pas d'une synthèse de modèle.
"""
from __future__ import annotations

import re
import time
from typing import Any

from backend.factory import chronologie, delais, pilotage, preuves
from backend.factory.etats import TERMINAUX, Etat
from backend.factory.store import StoreFactory

#: Longueur d'une leçon : elle finit dans une mémoire relue par un prompt.
LECON_MAX = 300


def _duree(e: dict[str, Any]) -> float:
    return max(0.0, (e["fin"] or e["debut"]) - e["debut"]) if e.get("debut") else 0.0


def _cause(sortie: str) -> str:
    """La section « Cause » d'un FAILURE_DIAGNOSIS, si le rôle l'a écrite."""
    m = re.search(r"##\s*Cause\s*\n(.+?)(?:\n##|\Z)", sortie or "", re.S)
    return " ".join(m.group(1).split())[:LECON_MAX] if m else ""


def lecons(interventions: list[dict[str, Any]], historique: list[dict[str, Any]]) -> list[str]:
    """Ce que ce travail enseigne, en faits : chaque finding rendu par une
    revue, chaque cause diagnostiquée, chaque blocage typé."""
    sortie: list[str] = []
    for e in interventions:
        for f in e["findings"] if e["verdict"] == "CHANGES" else ():
            sortie.append(f"{e['role']} (cycle {e['cycle']}) : {f.get('texte', '')}"[:LECON_MAX])
        if e["role"] == "FAILURE_DIAGNOSIS" and e["statut"] == "termine":
            cause = _cause(e["sortie"])
            if cause:
                sortie.append(f"cause d'une réparation (cycle {e['cycle']}) : {cause}")
    for h in historique:
        if h["vers"] == Etat.BLOCKED.value:
            sortie.append(f"blocage « {h['raison']} » : {h['detail']}"[:LECON_MAX])
    return list(dict.fromkeys(sortie))


_VIDE = re.compile(r"^(ras|rien|aucune?s?|néant|n/a|\W*)\.?$", re.I)


def suggestions(interventions: list[dict[str, Any]], cycle: int) -> list[str]:
    """Les remarques non bloquantes (« ## Notes ») des revues du dernier cycle : des améliorations que le travail n'a pas
    à corriger mais que la Factory ne laisse pas se perdre. Lues dans la sortie des revues, jamais résumées."""
    sortie: list[str] = []
    for e in interventions:
        if e["cycle"] != cycle or e["verdict"] not in ("PASS", "CHANGES"):
            continue
        m = re.search(r"##\s*Notes\s*\n(.*)\Z", e["sortie"] or "", re.S | re.I)
        for ligne in (m.group(1).splitlines() if m else ()):
            texte = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ligne).strip()
            if texte and not _VIDE.match(texte):
                sortie.append(f"{e['role']} : {texte}"[:LECON_MAX])
    return list(dict.fromkeys(sortie))[:20]


def cout(interventions: list[dict[str, Any]]) -> dict[str, Any]:
    """Ce que le travail a coûté, mesuré : appels d'outils, échecs, pannes, bascules de fenêtre, par rôle."""
    par_role: dict[str, dict[str, Any]] = {}
    for e in interventions:
        if e["statut"] in ("non_applicable", "reporte"):
            continue
        c, act = e.get("contexte") or {}, (e.get("contexte") or {}).get("activite") or {}
        r = par_role.setdefault(e["role"], {"interventions": 0, "duree_s": 0.0, "appels": 0, "echecs": 0,
                                            "part_de_fenetre_max": 0.0, "bascule": False})
        r["interventions"] += 1
        r["duree_s"] = round(r["duree_s"] + _duree(e), 1)
        r["appels"] += int(act.get("appels") or 0)
        r["echecs"] += int(act.get("echecs") or 0)
        r["part_de_fenetre_max"] = max(r["part_de_fenetre_max"], float(c.get("part_de_fenetre") or 0))
        r["bascule"] = r["bascule"] or bool(c.get("modele_engage"))
    return {"par_role": par_role,
            "appels": sum(r["appels"] for r in par_role.values()),
            "echecs": sum(r["echecs"] for r in par_role.values()),
            "pannes": sum(1 for e in interventions if e["verdict"] == "INVALIDE")}


def construire(store: StoreFactory, tid: str, *, detail: bool = True) -> dict[str, Any]:
    """`detail` : la chronologie de chaque intervention, lue dans le journal de l'agent."""
    t = store.lire(tid)
    interventions = store.executions(tid)
    historique = store.transitions(tid)
    ch = t.get("changements") or {}
    verif = ch.get("verification") or {}
    termine = Etat(t["statut"]) in TERMINAUX
    fin = t["fini_le"] or time.time()
    qualite = ch.get("qualite") or "non_mesuree"
    reel = [e for e in interventions if e["statut"] in ("termine", "erreur", "bloque")]
    modeles: dict[str, int] = {}
    for e in reel:
        if e["modele"]:
            modeles[e["modele"]] = modeles.get(e["modele"], 0) + 1
    findings_ouverts = [f"{e['role']} #{f.get('n')} : {f.get('texte', '')}"
                        for e in store.executions(tid, cycle=t["cycle"])
                        if e["verdict"] == "CHANGES" for f in e["findings"]]
    return {
        "travail_id": tid, "titre": t["titre"], "statut": t["statut"], "termine": termine,
        # Jamais `success` seul : la paire porte l'information.
        "succes": t["statut"] == Etat.COMPLETED.value and qualite != "contredite",
        "qualite": qualite,
        "raison": (historique[-1]["raison"] + (f" — {historique[-1]['detail']}" if historique[-1]["detail"] else ""))
        if historique else "",
        "duree_totale_s": round(fin - t["cree_le"], 1),
        "duree_roles_s": round(sum(_duree(e) for e in reel), 1),
        "cycles": t["cycle"], "reprises": t["reprises"], "max_reprises": t["max_reprises"],
        "fichiers": {"crees": verif.get("created", []), "modifies": verif.get("modified", []),
                     "supprimes": verif.get("deleted", [])},
        "tests": verif.get("tests") if isinstance(verif.get("tests"), dict) else None,
        # La preuve qui remplace l'audit quand elle existe : sans elle dans le rapport, un COMPLETED sans audit ne se justifie pas.
        "acceptation": {"fichiers": sorted((ch.get("acceptation") or {}).get("fichiers") or []),
                        **{k: ((ch.get("acceptation") or {}).get("dernier") or {}).get(k)
                           for k in ("verts", "rouges", "passed")}} if ch.get("acceptation") else None,
        "modeles": modeles,
        "interventions": [{"role": e["role"], "cycle": e["cycle"], "statut": e["statut"],
                           "verdict": e["verdict"], "modele": e["modele"],
                           "duree_s": round(_duree(e), 1),
                           **({"chronologie": chronologie.du_journal(e["debut"], e["fin"])}
                              if detail and e.get("debut") and e.get("fin") else {})} for e in interventions],
        "gate": t.get("decision") or {},
        "criteres": preuves.rattacher(
            t.get("criteres") or [], t.get("workspace") or "",
            (verif.get("tests") or {}).get("passed") if isinstance(verif.get("tests"), dict) else None),
        "findings_ouverts": findings_ouverts,
        # Les décisions de la Factory sont ses transitions : qui, quand, pourquoi.
        "decisions": [{"de": h["de"], "vers": h["vers"], "raison": h["raison"],
                       "detail": h["detail"][:300], "le": h["le"]} for h in historique],
        "lecons": lecons(interventions, historique),
        "suggestions": suggestions(interventions, t["cycle"]),
        "cout": cout(interventions),
    }


def durees_par_parcours(store: StoreFactory, constructeur: str) -> dict[str, dict[str, Any]]:
    """Le temps médian d'un travail réussi, en court et en complet, avec le constructeur d'aujourd'hui, tous projets confondus : par
    projet, il n'y a presque jamais deux exemples de chaque. Sous `COMPARABLES_MIN`, la durée manque et l'écran le dit."""
    import statistics

    durees: dict[str, list[float]] = {"court": [], "complet": []}
    for t in store.lister(limite=200):
        if t["statut"] != Etat.COMPLETED.value or pilotage.rapide(t):
            continue
        siennes = durees["court" if pilotage.court(t) else "complet"]
        if len(siennes) >= 20 or (constructeur and delais.constructeur(store, t["id"]) != constructeur):
            continue
        if (d := delais.duree_active(store, t["id"])) > 0:
            siennes.append(d)
    return {k: {"travaux": len(v), **({"duree_s": round(statistics.median(v), 1)} if len(v) >= delais.COMPARABLES_MIN else {})}
            for k, v in durees.items()}


def estimation(store: StoreFactory, projet_id: str = "", *, limite: int = 20) -> dict[str, Any]:
    """Ce que des travaux comparables ont coûté, tiré des travaux terminés (projet donné, sinon tous) : durée totale,
    cycles, taux de réussite et durée par rôle. Des médianes de faits persistés — jamais une prévision de modèle ; sans
    travail terminé, `travaux` vaut 0 et rien n'est inventé."""
    import statistics

    termines = [t for t in store.lister(limite=200)
                if Etat(t["statut"]) in TERMINAUX and (not projet_id or t["projet_id"] == projet_id)][:limite]
    # Les modèles changent, les durées avec : dès que deux travaux ont été construits par le modèle d'aujourd'hui, eux seuls comptent.
    actuel = delais._constructeur_actuel()  # noqa: SLF001
    recents = [t for t in termines if actuel and delais.constructeur(store, t["id"]) == actuel]
    termines = recents if len(recents) >= delais.COMPARABLES_MIN else termines
    parcours = durees_par_parcours(store, actuel)
    if not termines:
        return {"travaux": 0, "projet_id": projet_id, "parcours": parcours}
    rapports = [construire(store, t["id"]) for t in termines]
    par_role: dict[str, list[float]] = {}
    for r in rapports:
        for i in r["interventions"]:
            if i["statut"] in ("termine", "erreur") and i["duree_s"] > 0:
                par_role.setdefault(i["role"], []).append(i["duree_s"])
    return {"travaux": len(rapports), "projet_id": projet_id, "parcours": parcours,
            "duree_mediane_s": round(statistics.median(r["duree_roles_s"] for r in rapports), 1),
            "cycles_median": statistics.median(r["cycles"] for r in rapports),
            "taux_reussite": round(sum(1 for r in rapports if r["succes"]) / len(rapports), 2),
            "duree_par_role_s": {k: round(statistics.median(v), 1) for k, v in sorted(par_role.items())}}
