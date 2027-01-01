import type { KnowledgeEdge, KnowledgeGraph, KnowledgeNode } from "@/types/hermes";

/** `GET /memory/graph?forme=compacte` : un nœud est une ligne, un lien deux rangs (`compact_graph_dto`, 2026-12-23). */
export interface GrapheCompact {
  forme: "compacte";
  types: string[];
  relations: string[];
  nodes: [string, number, string, string | null, string | null, Record<string, unknown>?][];
  edges: [number, number, number][];
}

export function deplier(g: GrapheCompact | KnowledgeGraph): KnowledgeGraph {
  if (!("forme" in g)) return g;
  const nodes: KnowledgeNode[] = g.nodes.map(([id, type, label, cree_le, maj_le, metadata]) =>
    ({ id, type: g.types[type], label, cree_le, maj_le, metadata: metadata ?? {} }));
  const edges: KnowledgeEdge[] = g.edges.map(([s, t, r]) => ({ source: nodes[s].id, target: nodes[t].id, relation: g.relations[r] }));
  return { nodes, edges };
}
