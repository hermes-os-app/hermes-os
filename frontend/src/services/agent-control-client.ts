import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface AgentSessionInterruptResult {
  applique: boolean;
  erreur: string | null;
  etat?: "demande_envoyee";
}

export interface LiveAgentSession {
  cle: string;
  tours: number;
  inactivite_s: number;
}

export interface LiveAgentSessionsResult {
  disponible: boolean;
  erreur: string | null;
  sessions: LiveAgentSession[];
}

async function lireJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw await refusDe(response);
  return response.json() as Promise<T>;
}

export async function listLiveAgentSessions(): Promise<LiveAgentSessionsResult> {
  const response = await fetch(`${API_BASE}/bridge/agent/sessions/live`, {
    method: "GET",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
  });

  return lireJson<LiveAgentSessionsResult>(response);
}

export async function interruptAgentSession(
  sessionKey: string,
): Promise<AgentSessionInterruptResult> {
  const response = await fetch(
    `${API_BASE}/bridge/agent/sessions/${encodeURIComponent(sessionKey)}/interrupt`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    },
  );

  return lireJson<AgentSessionInterruptResult>(response);
}
