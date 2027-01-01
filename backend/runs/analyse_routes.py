"""Statistiques par route modèle + agent — §9.3 A-6.

Repris d'OpenJarvis (`traces/analyzer.py`) pour la mesure seule : pour
chaque couple (agent, modèle), combien d'exécutions, combien abouties,
pourquoi les autres ont échoué, combien de temps et de jetons.

**Les sources, et pourquoi pas l'`event_store`.** La roadmap citait
l'`event_store`. Vérifié le 2026-09-29 : `SQLEventStore` n'est instancié
par aucun chemin de production, et le journal durable d'`EventBusImpl`
ne contient que `runtime.started`/`runtime.stopped` — aucun événement
par inférence. Les deux traces qui portent réellement (agent, modèle,
issue) sont :

* le **registre des runs** (`runs`) pour les missions — statut, cause,
  jetons, horodatages ;
* l'**audit** (`audit_log`) pour la conversation — agent, décision de
  routage, TTFT, débit.

Un taux calculé sur zéro exécution est rendu `None`, jamais 100 %
(`vue_operations._taux_mesure`, même raison). Les runs non terminés ne
comptent ni en réussite ni en échec : ils ne sont pas encore arrivés.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Iterable, Optional

_TERMINAUX = {"reussi", "echoue", "abandonne", "perdu"}


def _duree_s(debut: Optional[str], fin: Optional[str]) -> Optional[float]:
    if not debut or not fin:
        return None
    try:
        return (datetime.fromisoformat(fin) - datetime.fromisoformat(debut)).total_seconds()
    except ValueError:
        return None


def _quantile(valeurs: list[float], q: float) -> Optional[float]:
    if not valeurs:
        return None
    if len(valeurs) == 1:
        return round(valeurs[0], 2)
    return round(statistics.quantiles(valeurs, n=100, method="inclusive")[int(q * 100) - 1], 2)


def _taux(reussis: int, termines: int) -> Optional[float]:
    return round(100.0 * reussis / termines, 1) if termines else None


def routes_des_runs(runs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrège des runs (`Run.to_dict()`) par (agent, modèle, runtime)."""
    groupes: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        groupes[(r.get("agent") or "", r.get("modele") or "", r.get("runtime") or "")].append(r)

    routes = []
    for (agent, modele, runtime), liste in groupes.items():
        statuts = Counter(r.get("statut") for r in liste)
        termines = sum(n for s, n in statuts.items() if s in _TERMINAUX)
        durees = [d for r in liste
                  if (d := _duree_s(r.get("demarre_le"), r.get("fini_le"))) is not None]
        sorties = [int(r.get("jetons_sortie") or 0) for r in liste
                   if r.get("statut") in _TERMINAUX]
        causes = Counter(r.get("cause") for r in liste
                         if r.get("statut") in ("echoue", "perdu", "abandonne"))
        routes.append({
            "source": "runs",
            "agent": agent, "modele": modele, "runtime": runtime,
            "executions": len(liste),
            "terminees": termines,
            "reussies": statuts.get("reussi", 0),
            "taux_reussite": _taux(statuts.get("reussi", 0), termines),
            "statuts": dict(statuts),
            "causes": {(c or "non_nommee"): n for c, n in causes.most_common()},
            "duree_p50_s": _quantile(durees, 0.50),
            "duree_p95_s": _quantile(durees, 0.95),
            "jetons_sortie_moyens": round(statistics.fmean(sorties), 1) if sorties else None,
            "reprises": sum(1 for r in liste if int(r.get("tentative") or 1) > 1),
        })
    return sorted(routes, key=lambda r: (-r["executions"], r["agent"], r["modele"]))


def routes_du_chat(entrees: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrège des entrées d'audit (`audit_log.to_dict`) par (agent, modèle).

    Le modèle est celui que la décision de routage a retenu
    (`model_selected`) ; une entrée sans décision est comptée sous un
    modèle vide plutôt qu'écartée — la cacher embellirait le taux."""
    groupes: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for e in entrees:
        decision = e.get("routing_decision")
        if isinstance(decision, str):
            try:
                decision = json.loads(decision)
            except ValueError:
                decision = None
        modele = (decision.get("model_selected") or "") if isinstance(decision, dict) else ""
        groupes[(e.get("agent") or "", modele)].append(e)

    routes = []
    for (agent, modele), liste in groupes.items():
        reussies = sum(1 for e in liste if e.get("result") == "success")
        ttft = [e["first_token_ms"] / 1000.0 for e in liste if e.get("first_token_ms")]
        debits = [e["tokens_per_second"] for e in liste if e.get("tokens_per_second")]
        durees = [e["duration_ms"] / 1000.0 for e in liste if e.get("duration_ms")]
        routes.append({
            "source": "audit",
            "agent": agent, "modele": modele, "runtime": "",
            "executions": len(liste),
            "terminees": len(liste),
            "reussies": reussies,
            "taux_reussite": _taux(reussies, len(liste)),
            "ttft_p50_s": _quantile(ttft, 0.50),
            "debit_moyen_tps": round(statistics.fmean(debits), 1) if debits else None,
            "duree_p50_s": _quantile(durees, 0.50),
            "duree_p95_s": _quantile(durees, 0.95),
        })
    return sorted(routes, key=lambda r: (-r["executions"], r["agent"], r["modele"]))
