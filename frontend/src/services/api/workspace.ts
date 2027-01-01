import { fetchJSON, unwrap } from "./base";

// ── Workspace (P-001) ─────────────────────────────────────
// Le backend expose la création, le verrouillage, la libération et la
// suppression d'espaces de travail depuis HOS-047 ; aucun écran ne les
// atteignait.

export interface WorkspaceDTO {
  workspace_id: string;
  mission_id?: string;
  agent_id?: string;
  status?: string;
  path?: string;
  locked?: boolean;
  created_at?: string;
}

export const workspaceClient = {
  list: () =>
    fetchJSON<unknown>("/workspace").then((d) => unwrap<WorkspaceDTO>(d, "workspaces")),
  get: (id: string) => fetchJSON<WorkspaceDTO>(`/workspace/${id}`),
  status: (id: string) => fetchJSON<Record<string, unknown>>(`/workspace/${id}/status`),
  artifacts: (id: string) =>
    fetchJSON<unknown>(`/workspace/${id}/artifacts`).then((d) =>
      unwrap<Record<string, unknown>>(d, "artifacts")),
  create: (data: Record<string, unknown>) =>
    fetchJSON<WorkspaceDTO>("/workspace", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  lock: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/workspace/${id}/lock`, { method: "POST" }),
  release: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/workspace/${id}/release`, { method: "POST" }),
  remove: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/workspace/${id}`, { method: "DELETE" }),
};
