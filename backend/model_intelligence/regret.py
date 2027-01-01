"""Regret de routage : ce que le choix a coûté face aux alternatives connues.

## Ce qui est mesuré, ce qui est estimé

Après une exécution, on connaît le résultat **réel** du candidat retenu. Le
résultat qu'aurait obtenu une alternative, on ne le connaît pas — sauf si
une exécution *shadow* l'a fait tourner sur la même tâche (`shadow.py`).
Sans shadow, la seule chose honnête est une **estimation historique** :
le comportement passé de l'alternative sur le même type de tâche, tiré du
journal des décisions.

Chaque opportunité porte donc sa base :

* `shadow_measured` — l'alternative a réellement tourné sur cette tâche ;
* `historical_estimate` — son passé sur ce type de tâche, avec l'effectif ;
* `insufficient_data` — rien ne permet de comparer.

Une estimation n'est jamais présentée comme un contrefactuel mesuré.

## Les deux opportunités reconnues

* **fiabilité** — le choix a échoué (par sa faute) alors qu'une
  alternative réussit ≥ 80 % sur ce type de tâche ;
* **vitesse** — le choix a réussi, mais une alternative au moins aussi
  fiable termine ce type de tâche en ≤ 2/3 du temps (médiane).

Le regret est l'écart relatif de la meilleure opportunité (0 = aucun).
"""

from __future__ import annotations

import statistics
from typing import Any, Callable, Optional

#: Effectif minimal d'un historique pour qu'il serve d'estimation.
MIN_HISTORIQUE = 3
SEUIL_FIABILITE = 0.80
RATIO_VITESSE = 2 / 3


def historique(decisions: list[dict[str, Any]], model: str, task_type: str) -> dict[str, Any]:
    """Le passé de `model` sur `task_type`, d'après les décisions jugées
    où il a **réellement servi** (`executed_model`, pas le modèle choisi)."""
    from .model_profiler import _imputable_au_modele

    juges, succes, durees = 0, 0, []
    for d in decisions:
        sortie = d.get("outcome") or {}
        if sortie.get("success") is None:
            continue
        if (sortie.get("executed_model") or "") != model:
            continue
        if ((d.get("task") or {}).get("task_type") or "") != task_type:
            continue
        if sortie["success"]:
            juges += 1
            succes += 1
            if sortie.get("duration_ms"):
                durees.append(float(sortie["duration_ms"]))
        elif _imputable_au_modele(sortie.get("cause") or ""):
            juges += 1
    return {"model": model, "n": juges,
            "success_rate": round(succes / juges, 3) if juges else None,
            "median_duration_ms": round(statistics.median(durees), 1) if durees else None}


def evaluer_regret(decision: dict[str, Any], outcome: dict[str, Any],
                   historique_de: Callable[[str, str], dict[str, Any]],
                   shadows: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    from .model_profiler import _imputable_au_modele

    task_type = (decision.get("task") or {}).get("task_type") or ""
    choisi = outcome.get("executed_model") or (decision.get("selected") or {}).get("model_id") or ""
    alternatives = [c["model_id"] for c in decision.get("candidates") or []
                    if c.get("model_id") and c["model_id"] != choisi]
    succes = outcome.get("success")
    duree = outcome.get("duration_ms")
    echec_du_modele = succes is False and _imputable_au_modele(outcome.get("cause") or "")

    opportunites: list[dict[str, Any]] = []
    for s in shadows or []:
        if s.get("status") != "completed" or s.get("model") == choisi:
            continue
        if echec_du_modele and s.get("success"):
            opportunites.append({"kind": "reliability", "model": s["model"], "basis": "shadow_measured",
                                 "gain": 1.0, "detail": "le shadow a réussi là où le choix a échoué"})
        elif succes and s.get("success") and duree and s.get("duration_ms") and s["duration_ms"] <= duree * RATIO_VITESSE:
            opportunites.append({"kind": "speed", "model": s["model"], "basis": "shadow_measured",
                                 "gain": round(1 - s["duration_ms"] / duree, 3),
                                 "detail": f"{s['duration_ms']:.0f} ms contre {duree:.0f} ms (shadow, même tâche)"})

    compares = 0
    hist_choisi = historique_de(choisi, task_type) if choisi else {"n": 0}
    for alt in alternatives:
        h = historique_de(alt, task_type)
        if h["n"] < MIN_HISTORIQUE:
            continue
        compares += 1
        if echec_du_modele and (h["success_rate"] or 0) >= SEUIL_FIABILITE:
            opportunites.append({
                "kind": "reliability", "model": alt, "basis": "historical_estimate",
                "gain": round(h["success_rate"], 3),
                "detail": f"{alt} réussit {h['success_rate']:.0%} sur {h['n']} tâche(s) « {task_type} »",
                "samples": h["n"]})
        elif (succes and duree and h["median_duration_ms"]
              and (h["success_rate"] or 0) >= (hist_choisi.get("success_rate") or 0)
              and h["median_duration_ms"] <= duree * RATIO_VITESSE):
            opportunites.append({
                "kind": "speed", "model": alt, "basis": "historical_estimate",
                "gain": round(1 - h["median_duration_ms"] / duree, 3),
                "detail": (f"{alt} : médiane {h['median_duration_ms']:.0f} ms sur {h['n']} tâche(s) "
                           f"contre {duree:.0f} ms ici"),
                "samples": h["n"]})

    if opportunites:
        meilleure = max(opportunites, key=lambda o: o["gain"])
        base = ("shadow_measured" if any(o["basis"] == "shadow_measured" for o in opportunites)
                else "historical_estimate")
        return {"regret": meilleure["gain"], "basis": base, "best_opportunity": meilleure,
                "opportunities": opportunites, "alternatives_compared": compares}
    if compares == 0 and not shadows:
        return {"regret": None, "basis": "insufficient_data", "best_opportunity": None,
                "opportunities": [], "alternatives_compared": 0}
    return {"regret": 0.0, "basis": "historical_estimate" if compares else "shadow_measured",
            "best_opportunity": None, "opportunities": [], "alternatives_compared": compares}


def sante_du_routage(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrégat des regrets journalisés : combien de décisions jugées, combien
    avec une opportunité, de quel type, sur quelle base."""
    jugees = [d for d in decisions if (d.get("outcome") or {}).get("regret") is not None]
    avec_regret = [d for d in jugees
                   if (d["outcome"]["regret"] or {}).get("regret")]
    par_type: dict[str, int] = {}
    par_base: dict[str, int] = {}
    for d in avec_regret:
        r = d["outcome"]["regret"]
        kind = (r.get("best_opportunity") or {}).get("kind", "?")
        par_type[kind] = par_type.get(kind, 0) + 1
        par_base[r.get("basis", "?")] = par_base.get(r.get("basis", "?"), 0) + 1
    evaluables = [d for d in jugees if d["outcome"]["regret"].get("basis") != "insufficient_data"]
    return {
        "decisions_with_outcome": len(jugees),
        "evaluable": len(evaluables),
        "with_regret": len(avec_regret),
        "regret_rate": round(len(avec_regret) / len(evaluables), 3) if evaluables else None,
        "by_kind": par_type, "by_basis": par_base,
    }


__all__ = ["MIN_HISTORIQUE", "evaluer_regret", "historique", "sante_du_routage"]
