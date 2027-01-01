import type { Agent } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Agents ───────────────────────────────────────────
/** GET /api/v1/agents renvoie `agent_id`, `preferred_runtime` et
 *  `preferred_model` — pas `id`, `type` ni `runtime`. Chaque agent avait donc
 *  `id === undefined`, ce qui donnait dix clés React identiques (« Each child
 *  in a list should have a unique key ») et un `type` vide sous chaque nom
 *  dans le Dashboard. On projette ici la charge utile réelle sur le type
 *  Agent, en gardant les champs d'origine. */
function toAgent(raw: Record<string, any>): Agent {
  return {
    ...raw,
    id: raw.id ?? raw.agent_id ?? raw.name,
    name: raw.name ?? raw.agent_id ?? "(inconnu)",
    type: raw.type ?? raw.preferred_model ?? "",
    runtime: raw.runtime ?? raw.preferred_runtime ?? "",
    capabilities: Array.isArray(raw.capabilities) ? raw.capabilities : [],
    // AgentStatus (types/hermes.ts) is declared uppercase; the backend's
    // AgentStatus enum values are lowercase ("ready", "busy", ...). Without
    // this, every status-keyed lookup (statusBadge, dashboard counts,
    // disabled-state checks) silently missed for every agent.
    status: String(raw.status ?? "").toUpperCase(),
  } as Agent;
}

export const agentsClient = {
  list: () =>
    fetchJSON<unknown>("/agents")
      .then((d) => unwrap<Record<string, any>>(d, "agents"))
      .then((rows) => rows.map(toAgent)),
  start: (id: string) => fetchJSON<Agent>(`/agents/${id}/start`, { method: "POST" }),
  stop: (id: string) => fetchJSON<Agent>(`/agents/${id}/stop`, { method: "POST" }),
  pause: (id: string) => fetchJSON<Agent>(`/agents/${id}/pause`, { method: "POST" }),
  metrics: () => fetchJSON<Record<string, number>>("/agents/metrics"),
};
