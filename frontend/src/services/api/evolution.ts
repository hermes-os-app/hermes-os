import { fetchJSON } from "./base";

// ── Evolution (R-001: real endpoints, no client-side mocks) ─────────
//
// The Evolution Center used to render module-level MOCK_PROPOSALS /
// MOCK_REPORTS constants, so its counters were fabricated in the browser no
// matter what the backend said. These call the real /api/v1/evolution routes.

export interface EvolutionProposalDTO {
  proposal_id: string;
  evolution_type: string;
  target_component: string;
  description: string;
  expected_gain: number;
  risk_level: string;
  confidence: number;
  status: string;
}

export interface EvolutionReportDTO {
  report_id: string;
  improvements_found: number;
  applied_changes: string[];
  rejected_changes: string[];
  /** Gain réalisé et mesuré — null quand rien ne l'a mesuré (aucun applicateur réel n'existe, 2026-09-26). */
  total_gain_percent: number | null;
}

export const evolutionClient = {
  proposals: (status?: string) =>
    fetchJSON<EvolutionProposalDTO[]>(
      status ? `/evolution/proposals?status=${encodeURIComponent(status)}` : "/evolution/proposals",
    ),
  reports: (limit = 10) => fetchJSON<EvolutionReportDTO[]>(`/evolution/reports?limit=${limit}`),
  approve: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/evolution/approve/${id}`, { method: "POST" }),
  apply: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/evolution/apply/${id}`, { method: "POST" }),
  // POST /evolution/simulate/{id} existe côté backend et n'avait aucun appelant.
  simulate: (id: string) =>
    fetchJSON<Record<string, unknown>>(`/evolution/simulate/${id}`, { method: "POST" }),
};
