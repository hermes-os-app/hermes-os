"""La mémoire d'intelligence, lue depuis le magasin persistant (HOS-065B, refondu).

## Ce que ce module était

Trois listes de processus — « épisodique », « procédurale », « graphe » —
que le docstring d'origine présentait comme branchées sur la Mémoire
unifiée, et qui ne l'étaient pas. Un redémarrage les vidait ; seule
`record_model_for_task` était appelée, et `get_best_model_for_task` ne
répondait donc qu'après trois missions *dans la même vie du processus*.

## Ce qu'il est

Une vue sur le magasin d'intelligence (`intelligence_store`), sans état
propre :

* **épisodique** — les décisions journalisées et leurs résultats réels
  (`intel_decision`), écrits par `DecisionService` ;
* **procédurale** — les règles « pour ce type de tâche, ce modèle »,
  avec leurs compteurs réels (`intel_rule`) ;
* **sémantique / graphe** — les relations `MODEL_USED_FOR_TASK`,
  `MODEL_OUTPERFORMED_MODEL`, `MODEL_RECOMMENDED_BY_CONTEXT`
  (`intel_relation`). Le graphe de la Mémoire unifiée en reçoit la
  projection au démarrage (`project_into_graph`) : une source de plus pour
  ce graphe, pas une seconde mémoire.

Tout survit au redémarrage, parce que rien ne vit ici.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Optional

from .decision_service import (
    REL_MODEL_OUTPERFORMED_MODEL,
    REL_MODEL_RECOMMENDED_BY_CONTEXT,
    REL_MODEL_USED_FOR_TASK,
)
from .model_intelligence_models import ModelDecision, ModelPerformanceRecord

#: Un épisode hors du chemin routé — exécution ou décision sans journal.
REL_EPISODE = "EPISODE"

#: Un modèle ne devient « le meilleur pour » un type de tâche qu'après ce
#: nombre d'usages jugés. Deux succès ne font pas une règle.
MIN_USAGES = 3


class ModelMemoryAdapter:
    def __init__(self, store: Any = None) -> None:
        if store is None:
            from .intelligence_store import get_store

            store = get_store()
        self._store = store

    # ── épisodique ───────────────────────────────────────────────────

    def store_execution_episode(self, record: ModelPerformanceRecord) -> None:
        """Une exécution hors du chemin routé (aucune décision journalisée
        ne la couvre) : gardée comme épisode, et comme relation d'usage."""
        tt = getattr(record.task_type, "value", str(record.task_type))
        self._store.add_relation(REL_EPISODE, record.model_id, tt, {
            "kind": "execution", "success": record.success,
            "duration_ms": record.duration_ms, "tokens_used": record.tokens_used,
            "error_type": record.error_type, "timestamp": record.timestamp})
        self.record_model_for_task(record.model_id, tt, record.success)

    def store_decision_episode(self, decision: ModelDecision, task_description: str,
                               success: bool = False) -> None:
        tt = decision.task_context.task_type.value if decision.task_context else "general"
        self._store.add_relation(REL_EPISODE, decision.model_id, tt, {
            "kind": "decision", "task": task_description[:200], "success": success,
            "confidence": decision.confidence, "reason": decision.reason,
            "runtime": decision.runtime.value})

    def query_episodic_memory(self, model_id: str | None = None, task_type: str | None = None,
                              limit: int = 20) -> list[dict[str, Any]]:
        """Décisions journalisées et épisodes hors routage, du plus ancien
        au plus récent (les `limit` derniers)."""
        episodes = [{
            "decision_id": d["decision_id"], "kind": d.get("kind"),
            "model_id": (d.get("selected") or {}).get("model_id"),
            "task_type": (d.get("task") or {}).get("task_type"),
            "confidence": d.get("confidence"),
            "success": (d.get("outcome") or {}).get("success"),
            "executed_model": (d.get("outcome") or {}).get("executed_model"),
            "duration_ms": (d.get("outcome") or {}).get("duration_ms"),
            "timestamp": d.get("created_at"),
        } for d in self._store.decisions(limit=limit, model=model_id or "",
                                         task_type=task_type or "")]
        for rel in self._store.relations(relation=REL_EPISODE, source=model_id or "",
                                         target=task_type or "", limit=limit):
            meta = rel.get("metadata") or {}
            episodes.append({"decision_id": None, "kind": meta.get("kind"),
                             "model_id": rel["source"], "task_type": rel["target"],
                             "confidence": meta.get("confidence"), "success": meta.get("success"),
                             "executed_model": rel["source"] if meta.get("kind") == "execution" else None,
                             "duration_ms": meta.get("duration_ms"), "timestamp": rel["created_at"]})
        episodes.sort(key=lambda e: e["timestamp"] or 0)
        return episodes[-limit:]

    # ── procédurale ──────────────────────────────────────────────────

    def learn_effective_rule(self, pattern: str, recommendation: dict[str, Any]) -> None:
        regle = self._store.rule(pattern) or {"pattern": pattern, "models": {},
                                              "created_at": time.time()}
        entrees = regle.setdefault("entries", [])
        entrees.append({"pattern": pattern, "recommendation": recommendation,
                        "confidence": recommendation.get("confidence", 0.5),
                        "success_count": 1, "failure_count": 0,
                        "created_at": time.time()})
        regle["entries"] = entrees[-10:]
        regle["updated_at"] = time.time()
        self._store.save_rule(pattern, regle)

    def reinforce_rule(self, pattern: str, index: int = -1, success: bool = True) -> None:
        regle = self._store.rule(pattern)
        entrees = (regle or {}).get("entries") or []
        if not (0 <= index < len(entrees)):
            return
        entree = entrees[index]
        entree["success_count" if success else "failure_count"] += 1
        entree["confidence"] = entree["success_count"] / max(
            entree["success_count"] + entree["failure_count"], 1)
        regle["updated_at"] = time.time()
        self._store.save_rule(pattern, regle)

    def query_procedural_memory(self, pattern: str) -> list[dict[str, Any]]:
        """Règles du motif exact, puis des motifs qui partagent un mot ; les
        règles apprises des exécutions (`task:<type>`) y figurent avec leurs
        compteurs réels."""
        mots = set(pattern.lower().split())
        exactes: list[dict[str, Any]] = []
        floues: list[dict[str, Any]] = []
        for regle in self._store.rules():
            motif = str(regle.get("pattern", ""))
            cible = exactes if motif == pattern else (
                floues if mots & set(motif.lower().replace(":", " ").replace("_", " ").split()) else None)
            if cible is None:
                continue
            cible.extend(regle.get("entries") or [])
            for modele, stats in (regle.get("models") or {}).items():
                juges = stats.get("successes", 0) + stats.get("failures", 0)
                if juges:
                    cible.append({"pattern": motif, "recommendation": {"model_id": modele},
                                  "confidence": round(stats["successes"] / juges, 3),
                                  "success_count": stats["successes"],
                                  "failure_count": stats["failures"], "learned_from": "executions"})
        tout = exactes + sorted(floues, key=lambda r: -r["confidence"])
        exactes.sort(key=lambda r: -r["confidence"])
        return (exactes + [r for r in tout if r not in exactes])[:5]

    # ── graphe ───────────────────────────────────────────────────────

    def add_kg_relation(self, relation_type: str, source: str, target: str,
                        metadata: dict[str, Any] | None = None) -> None:
        self._store.add_relation(relation_type, source, target, metadata or {})

    def record_model_for_task(self, model_id: str, task_type: str, success: bool) -> None:
        self.add_kg_relation(REL_MODEL_USED_FOR_TASK, model_id, task_type, {"success": success})

    def record_outperformance(self, winner: str, loser: str, context: str) -> None:
        self.add_kg_relation(REL_MODEL_OUTPERFORMED_MODEL, winner, loser, {"context": context})

    def query_knowledge_graph(self, relation_type: str | None = None, source: str | None = None,
                              target: str | None = None) -> list[dict[str, Any]]:
        return self._store.relations(relation=relation_type or "", source=source or "",
                                     target=target or "")

    def get_best_model_for_task(self, task_type: str) -> Optional[str]:
        """Le modèle au meilleur taux de réussite réel pour `task_type`,
        parmi ceux utilisés au moins `MIN_USAGES` fois. Seuls les échecs
        imputables au modèle comptent (HOS-231)."""
        scores: defaultdict[str, dict[str, int]] = defaultdict(lambda: {"success": 0, "total": 0})
        for rel in self.query_knowledge_graph(REL_MODEL_USED_FOR_TASK, target=task_type):
            meta = rel.get("metadata") or {}
            if not meta.get("success") and meta.get("imputable") is False:
                continue
            scores[rel["source"]]["total"] += 1
            if meta.get("success"):
                scores[rel["source"]]["success"] += 1
        juges = {m: s for m, s in scores.items() if s["total"] >= MIN_USAGES}
        if not juges:
            return None
        return max(juges, key=lambda m: juges[m]["success"] / juges[m]["total"])

    def get_stats(self) -> dict[str, Any]:
        return {
            "episodic_entries": self._store.count_decisions()
            + len(self._store.relations(relation=REL_EPISODE, limit=100000)),
            "procedural_patterns": len(self._store.rules()),
            "knowledge_graph_relations": self._store.count_relations(),
            "persistent": True,
        }


def project_into_graph(graph: Any, store: Any = None, *, limit: int = 2000) -> int:
    """Projeter les relations d'intelligence dans le graphe de la Mémoire
    unifiée (`memory.knowledge_graph.KnowledgeGraph`). Idempotent : les
    identifiants de nœuds sont stables (`model:<tag>`, `task_type:<type>`),
    et une relation n'est projetée qu'une fois par paire (agrégée, avec son
    effectif en poids). Rend le nombre d'arêtes projetées."""
    from backend.memory.memory_models import KnowledgeNode

    if store is None:
        from .intelligence_store import get_store

        store = get_store()
    paires: dict[tuple[str, str, str], int] = defaultdict(int)
    for rel in store.relations(limit=limit):
        if rel["type"] == REL_EPISODE:
            continue
        paires[(rel["type"], rel["source"], rel["target"])] += 1

    def _noeud(type_: str, nom: str) -> str:
        node_id = f"{type_}:{nom}"
        if graph.get_node(node_id) is None:
            graph.add_node(KnowledgeNode(node_id=node_id, node_type=type_, label=nom))
        return node_id

    existantes = {(e.source_id, e.target_id, e.relation) for e in graph.get_all_edges()}
    n = 0
    for (relation, source, cible), effectif in paires.items():
        if not source or not cible:
            continue
        src = _noeud("model", source)
        dst = _noeud("model" if relation == REL_MODEL_OUTPERFORMED_MODEL else "task_type", cible)
        if (src, dst, relation) in existantes:
            continue
        if graph.add_edge(src, dst, relation, weight=float(effectif)) is not None:
            existantes.add((src, dst, relation))
            n += 1
    return n


__all__ = ["MIN_USAGES", "ModelMemoryAdapter", "REL_MODEL_OUTPERFORMED_MODEL",
           "REL_MODEL_RECOMMENDED_BY_CONTEXT", "REL_MODEL_USED_FOR_TASK", "project_into_graph"]
