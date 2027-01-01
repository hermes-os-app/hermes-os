"""H1 (Factory v4) : un vrai travail a une durée estimée, et il s'arrête pour rendre compte quand il la dépasse nettement.

L'estimation est une médiane de faits : le temps de travail des travaux réussis de la même recette (`recettes.classer`), jamais une
prévision de modèle. Sans au moins deux comparables, rien n'est estimé et seul le plafond de 4 h s'applique.

Comparable veut dire : même recette, même parcours, même modèle constructeur. Jusqu'au 2026-12-30, la durée allait de la création à la
fin, attente de l'accord de l'opérateur comprise (133 min pour 39 min de travail sur m4 du 2026-11-16), et les anciens modèles comptaient.

Le travail se met en pause à 2 × l'estimation, et au plus tard à 4 h de travail, avec un rapport d'étape : l'opérateur
relit où il en est et le relance ou l'arrête. La fenêtre repart de zéro à la reprise ; le temps passé en pause ne compte pas.
"""
from __future__ import annotations

import statistics
import time
from typing import Any, Optional

from backend.factory import pilotage, recettes
from backend.factory.etats import TERMINAUX, Etat

FACTEUR = 2.0
PLAFOND_S = 4 * 3600.0
#: En dessous, l'estimation n'est pas une médiane mais une anecdote.
COMPARABLES_MIN = 2


def duree_active(store: Any, tid: str) -> float:
    """Le temps pendant lequel un rôle travaillait : ni la file, ni les pauses, ni l'attente d'un accord."""
    return sum(max(0.0, float(e["fin"]) - float(e["debut"])) for e in store.executions(tid) if e.get("fin") and e.get("debut"))


def constructeur(store: Any, tid: str) -> str:
    """Le modèle qui a construit ce travail (le dernier, s'il a fallu en changer)."""
    return next((e["modele"].split(", ")[-1] for e in reversed(store.executions(tid))
                 if e["role"] == "FACTORY_BUILDER" and e.get("modele")), "")


def _constructeur_actuel() -> str:
    from backend.factory import modeles
    from backend.factory.roles import registre

    try:
        return modeles.modele_du_role(registre().role("FACTORY_BUILDER")) or ""
    except Exception:  # noqa: BLE001 — sans catalogue lisible, tous les modèles restent comparables
        return ""


def _parcours(t: dict[str, Any]) -> tuple[bool, bool]:
    return pilotage.rapide(t), pilotage.court(t)


def estimer(store: Any, travail: dict[str, Any]) -> Optional[float]:
    """Temps de travail médian (s) des travaux réussis comparables, ou None."""
    actuel = _constructeur_actuel()
    recette = recettes.classer(travail["titre"], travail["demande"]).id
    durees = []
    for t in store.lister(limite=200):
        if t["id"] == travail["id"] or t["statut"] != Etat.COMPLETED.value or not t.get("fini_le"):
            continue
        if recettes.classer(t["titre"], t["demande"]).id != recette:
            continue
        if _parcours(t) != _parcours(travail) or (actuel and constructeur(store, t["id"]) != actuel):
            continue
        if (duree := duree_active(store, t["id"])) > 0:
            durees.append(duree)
        if len(durees) >= 20:
            break
    return round(statistics.median(durees), 1) if len(durees) >= COMPARABLES_MIN else None


def seuil(estimation_s: Optional[float]) -> float:
    return min(FACTEUR * estimation_s, PLAFOND_S) if estimation_s else PLAFOND_S


def fenetre(store: Any, travail: dict[str, Any], maintenant: Optional[float] = None) -> dict[str, Any]:
    """La fenêtre H1 du travail (`estimation_s`, `seuil_s`, `depart`), ouverte au besoin."""
    maintenant = time.time() if maintenant is None else maintenant
    h1 = dict((travail.get("changements") or {}).get("h1") or {})
    if "seuil_s" not in h1:
        est = estimer(store, travail)
        h1.update(estimation_s=est, seuil_s=seuil(est))
    if not h1.get("depart"):
        h1["depart"] = maintenant
    return h1


def depasse(h1: dict[str, Any], maintenant: Optional[float] = None) -> bool:
    maintenant = time.time() if maintenant is None else maintenant
    return bool(h1.get("depart")) and maintenant - float(h1["depart"]) > float(h1["seuil_s"])


def _duree(s: float) -> str:
    m = int(s // 60)
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} min"


def rapport_etape(travail: dict[str, Any], h1: dict[str, Any], maintenant: Optional[float] = None) -> str:
    """Le rapport d'étape : faits persistés seulement (état, cycle, réparations, tâches, temps)."""
    maintenant = time.time() if maintenant is None else maintenant
    ecoule = maintenant - float(h1["depart"])
    est = h1.get("estimation_s")
    raison = (f"{_duree(ecoule)} de travail pour une estimation de {_duree(est)} (médiane des travaux comparables réussis)"
              if est else f"{_duree(ecoule)} de travail, plafond de {_duree(PLAFOND_S)} atteint (aucune estimation : moins de "
              f"{COMPARABLES_MIN} travaux comparables réussis)")
    ch = travail.get("changements") or {}
    construction = ch.get("construction") or {}
    faites = construction.get("faites") or []
    plan = travail.get("plan") or []
    lignes = [f"Rapport d'étape : {raison}.",
              f"Étape {travail['statut']}, cycle {travail['cycle']}, réparations {travail['reprises']}/{travail['max_reprises']}."]
    if plan:
        lignes.append(f"Tâches : {len(faites)}/{len(plan)} réussies" + (f" ({', '.join(map(str, faites[:8]))})" if faites else "") + ".")
    if ch.get("echec"):
        lignes.append("Dernier problème mesuré : " + str(ch["echec"]).splitlines()[0][:300])
    lignes.append("Relance le travail pour une nouvelle fenêtre, ou arrête-le.")
    return "\n".join(lignes)


def est_actif(travail: dict[str, Any]) -> bool:
    return Etat(travail["statut"]) not in TERMINAUX
