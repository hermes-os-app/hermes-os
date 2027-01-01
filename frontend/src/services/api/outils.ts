import type { MCPServer, ToolDefinition, ToolExecution } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Tools ────────────────────────────────────────────
export interface ToolHealthSummary {
  total: number;
  healthy: number;
  degraded_or_unhealthy: number;
  avg_latency_ms: number;
}

/** Ce que `GET /tools/agent` rend : les outils que Hermes Agent peut
 *  reellement appeler, groupes par famille.
 *
 *  A distinguer de `ToolDefinition`, qui decrit une entree du registre
 *  declare — celui dont aucune entree n'a d'executeur. */
export interface AgentToolFamilyDTO {
  nom: string;
  total: number;
  outils: { nom: string; resume: string }[];
}

export interface AgentToolsDTO {
  success: boolean;
  total: number;
  familles: AgentToolFamilyDTO[];
}

export const toolsClient = {
  /** GET /tools/agent — la surface d'execution reelle (HOS-187). */
  agent: () => fetchJSON<AgentToolsDTO>("/tools/agent"),
  list: () => fetchJSON<unknown>("/tools").then((d) => unwrap<ToolDefinition>(d, "tools")),
  get: (id: string) => fetchJSON<ToolDefinition>(`/tools/${id}`),
  register: (data: Partial<ToolDefinition>) =>
    fetchJSON<ToolDefinition>("/tools/register", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  execute: (data: { tool_id: string; params: Record<string, unknown>; agent_id?: string }) =>
    fetchJSON<ToolExecution>("/tools/execute", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  select: (data: { task: Record<string, unknown>; agent_id?: string }) =>
    fetchJSON<{ tool_id: string; score: number; justification: string }>("/tools/select", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  // An aggregate, not a per-tool list: the endpoint returns
  // {total, healthy, degraded_or_unhealthy, avg_latency_ms}. Typing it as
  // ToolHealth[] made tools-center call .map() on an object (R-003).
  health: () => fetchJSON<ToolHealthSummary>("/tools/health"),
  metrics: () => fetchJSON<Record<string, number>>("/tools/metrics"),
  mcpServers: () => fetchJSON<unknown>("/mcp/servers").then((d) => unwrap<MCPServer>(d, "servers")),
  mcpConnect: (data: { server_name: string; transport: string; endpoint: string }) =>
    fetchJSON<MCPServer>("/mcp/connect", { method: "POST", body: JSON.stringify(data) }),
  mcpDisconnect: (data: { server_name: string }) =>
    fetchJSON<{ status: string }>("/mcp/disconnect", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
