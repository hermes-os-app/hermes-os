"""Neural Core 3D projection layer (mega-prompt §8/§9, 2026-09-26).

The Neural Core is a *visual projection* of `MemoryManager`/`KnowledgeGraph`
— never a second memory. This module holds no state of its own: it only
shapes what `KnowledgeGraph` already returns into a stable, typed contract
(`NeuralCoreGraphDTO`) for `GET /memory/graph`, and keeps large/sensitive
`KnowledgeNode.properties` out of the response.
"""

from __future__ import annotations

from typing import Any

from backend.memory.knowledge_graph import KnowledgeGraph

#: `KnowledgeNode.node_type` is a free-form string written by whoever
#: created the node (see the vocabulary comment on `KnowledgeGraph`). The
#: frontend renders a fixed set of shapes/colors, so anything outside this
#: map becomes "UNKNOWN" rather than silently breaking the 3D view.
_KNOWN_TYPES = {
    "mission": "MISSION",
    "task": "TASK",
    "agent": "AGENT",
    "runtime": "RUNTIME",
    "model": "MODEL",
    "skill": "SKILL",
    "workspace": "WORKSPACE",
    "doc": "DOCUMENT",
    "document": "DOCUMENT",
    "benchmark": "BENCHMARK",
    "decision": "DECISION",
    "incident": "INCIDENT",
    "memory": "MEMORY",
    "obsidian": "OBSIDIAN",
    # 2026-09-27 : sources ajoutées au graphe (alimentation_graphe.py).
    "role": "ROLE",
    "routage": "ROUTING",
    "conversation": "CONVERSATION",
    "capacite": "CAPABILITY",
    # 2026-10-02 : fonctionnalités du Lot E rendues visibles.
    "routine": "ROUTINE",
    "canal": "CHANNEL",
    "interface": "INTERFACE",
}

#: A single oversized or deeply nested property (a full document body, a
#: raw log dump) has no place in a graph view meant for orbit/zoom/select —
#: it belongs behind the entity's own detail route, reached via navigation.
_MAX_STR_LEN = 2048
_MAX_COLLECTION_LEN = 50


def _is_renderable(value: Any) -> bool:
    if isinstance(value, (str, bytes)):
        return len(value) <= _MAX_STR_LEN
    if isinstance(value, (dict, list, tuple, set)):
        return len(value) <= _MAX_COLLECTION_LEN
    return True


def _iso(d) -> str | None:
    return d.isoformat() if d is not None else None


def _node_dto(node_id: str, node_type: str, label: str, properties: dict[str, Any] | None,
              cree_le=None, maj_le=None) -> dict:
    props = properties or {}
    return {
        "cree_le": _iso(cree_le),
        "maj_le": _iso(maj_le),
        "id": node_id,
        "type": _KNOWN_TYPES.get(node_type.lower(), "UNKNOWN"),
        "label": label,
        "metadata": {k: v for k, v in props.items() if k != "provenance" and _is_renderable(v)},
        "provenance": props.get("provenance"),
    }


def _edge_dto(source: str, target: str, relation: str, weight: float = 1.0,
              properties: dict[str, Any] | None = None) -> dict:
    props = properties or {}
    return {
        "source": source,
        "target": target,
        "relation": relation,
        "weight": weight,
        "properties": {k: v for k, v in props.items() if _is_renderable(v)},
    }


def global_graph_dto(graph: KnowledgeGraph, limit: int | None = None) -> dict:
    """Le graphe entier : le Neural Core sert à voir la totalité des nœuds.

    Jusqu'au 2026-11-13, une coupure à 500 dans l'ordre d'insertion servait
    400 missions et tâches et cachait 311 nœuds sur 811, dont toutes les
    mémoires, les skills et les benchmarks : la vue « mémoire » ne montrait
    pas la mémoire. Les métadonnées lourdes restent filtrées par `_node_dto`
    (811 nœuds : voir le poids mesuré dans le CHANGELOG). `limit` ne sert plus
    qu'à un appelant qui le demande explicitement.
    """
    all_nodes = graph.find_nodes()
    nodes = all_nodes if limit is None else all_nodes[:limit]
    node_ids = {n.node_id for n in nodes}
    edges = [e for e in graph.get_all_edges() if e.source_id in node_ids and e.target_id in node_ids]
    return {
        "nodes": [_node_dto(n.node_id, n.node_type, n.label, n.properties, n.created_at, n.updated_at)
                  for n in nodes],
        "edges": [_edge_dto(e.source_id, e.target_id, e.relation, e.weight, e.properties) for e in edges],
        "truncated": len(nodes) < len(all_nodes),
    }


#: Ce que la vue d'ensemble lit des propriétés d'un nœud : tout le reste ne sert qu'à sa fiche, relue au clic.
_CLES_VUE = ("etat", "projet", "dernier", "derniere_activite", "maj_le", "maj", "fin", "debut", "created_at", "cree_le")


def compact_graph_dto(graph: KnowledgeGraph) -> dict:
    """Le graphe entier, sans une perte à l'écran, cinq fois plus léger (2026-12-23, audit C6).

    La forme ordinaire pesait 5,2 Mo pour 5 606 nœuds et 11 809 liens : chaque lien y répète deux identifiants d'une
    centaine de caractères, chaque nœud ses chemins et ses étiquettes que seule la fiche affiche. Ici un nœud est une
    ligne `[id, type, label, créé, modifié, propriétés utiles]`, et un lien deux rangs et une relation.
    """
    types: dict[str, int] = {}
    relations: dict[str, int] = {}
    rang: dict[str, int] = {}
    noeuds, liens = [], []
    for n in graph.find_nodes():
        rang[n.node_id] = len(noeuds)
        type_ = _KNOWN_TYPES.get(n.node_type.lower(), "UNKNOWN")
        props = {k: v for k, v in (n.properties or {}).items() if k in _CLES_VUE and v is not None and _is_renderable(v)}
        noeuds.append([n.node_id, types.setdefault(type_, len(types)), n.label, _iso(n.created_at), _iso(n.updated_at),
                       *([props] if props else [])])
    for e in graph.get_all_edges():
        if e.source_id in rang and e.target_id in rang:
            liens.append([rang[e.source_id], rang[e.target_id], relations.setdefault(e.relation, len(relations))])
    return {"forme": "compacte", "types": list(types), "relations": list(relations), "nodes": noeuds, "edges": liens}


def subgraph_dto(graph: KnowledgeGraph, node_id: str, depth: int = 2) -> dict:
    """Local traversal around `node_id`, built on `KnowledgeGraph.traverse()`
    (unchanged contract — its `max_depth` parameter and BFS shape are kept
    exactly as-is per the mega-prompt's compatibility requirement). This
    layer only re-shapes its output into the DTO contract and reattaches
    each node's full `properties` for the inspector panel.
    """
    raw = graph.traverse(node_id, max_depth=depth)
    nodes = []
    for n in raw["nodes"]:
        full = graph.get_node(n["id"])
        nodes.append(_node_dto(n["id"], n["type"], n["label"], full.properties if full else None,
                               full.created_at if full else None, full.updated_at if full else None))
    # `traverse()`'s BFS payload carries only source/target/relation per
    # edge (no weight/properties) — defaulted here rather than reworking a
    # tested, otherwise-unrelated method for this view alone.
    edges = [_edge_dto(e["source"], e["target"], e["relation"]) for e in raw["edges"]]
    return {"nodes": nodes, "edges": edges, "traversal_depth": raw["traversal_depth"]}
