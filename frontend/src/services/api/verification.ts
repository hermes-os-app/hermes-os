import { fetchJSON } from "./base";

// ── Verification ──────────────────────────────────────────
// Ces routes vivaient hors de /api/v1 et exigeaient une base secondaire.
// P-002 les republie sous le namespace canonique : le client n'a plus qu'une
// seule racine, comme tous les autres.

export interface VerificationRunnerDTO {
  name: string;
  kind: string;
  description: string;
}

export interface VerificationRunRequest {
  repo_path: string;
  runner: string;
  timeout?: number;
  project_id?: string;
}

export interface VerificationRunResult {
  ran: boolean;
  runner: string;
  kind: string;
  passed: boolean;
  exit_code: number | null;
  timed_out: boolean;
  verdict: string;
  reason: string;
  duration_seconds: number;
  output: string;
}

export const verificationClient = {
  runners: () =>
    fetchJSON<unknown>("/verification/runners").then((d) =>
      Array.isArray(d) ? (d as VerificationRunnerDTO[]) : []),
  // POST /verification/run — its payload *is* documented (VerificationRunRequest
  // in backend/api/routes/verification.py, visible at GET /openapi.json), unlike
  // what ValidationCenter used to claim. At the shipped autonomy_level of "low"
  // Aegis will refuse most calls (verdict != "allow", ran=false) — that refusal
  // is the real, honest answer, not a reason to hide the trigger.
  run: (data: VerificationRunRequest) =>
    fetchJSON<VerificationRunResult>("/verification/run", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
