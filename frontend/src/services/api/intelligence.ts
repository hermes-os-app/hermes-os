import { fetchJSON } from "./base";

// ── Intelligence : le journal de décisions et ce qu'il apprend ─────────
// Chaque champ numérique peut valoir `null` : NOT_MEASURED n'est jamais 0,
// et l'affichage doit le dire au lieu d'imprimer un zéro.

export type IntelBasis = "MEASURED" | "ESTIMATED" | "NOT_MEASURED" | "PENDING" | "ESTIMATE_ONLY" | string;

export interface IntelDecisionSummaryDTO {
  decision_id: string;
  created_at: number;
  kind: "primary" | "retry" | "cloud_fallback" | "advisory" | string;
  task: { task_id?: string; mission_id?: string; title?: string; task_type?: string };
  model: string | null;
  runtime: string | null;
  num_ctx: number | null;
  policy_version: number | null;
  confidence: number | null;
  calibrated_confidence: number | null;
  estimates_source: IntelBasis | null;
  outcome: null | {
    success: boolean | null;
    executed_model: string | null;
    override: boolean;
    duration_ms: number | null;
    regret: number | null;
    regret_basis: string | null;
  };
}

export interface IntelTraceStepDTO {
  step: string;
  label: string;
  data: unknown;
  basis?: IntelBasis;
  reason?: string;
}

export interface IntelDecisionDetailDTO {
  decision: Record<string, unknown> & { decision_id: string };
  trace: IntelTraceStepDTO[];
  children: IntelDecisionSummaryDTO[];
  shadows: Array<Record<string, unknown>>;
}

export interface IntelCalibrationDTO {
  verdict: "insufficient_data" | "over_confident" | "under_confident" | "well_calibrated" | "miscalibrated" | string;
  decisions: number;
  ece: number | null;
  brier: number | null;
  mean_confidence: number | null;
  observed_success: number | null;
  min_decisions: number;
  bins: Array<{ range: [number, number]; count: number; mean_confidence: number | null; observed_success: number | null }>;
}

export interface IntelTrendBucketDTO {
  from: number;
  to: number;
  decisions: number;
  success_rate: number | null;
  mean_regret: number | null;
}

export interface IntelDriftDTO {
  drift_id: string;
  model: string;
  kind?: string;
  status: string;
  detected_at?: number;
  changes?: Record<string, { before: unknown; after: unknown }>;
  message?: string;
  stale_measures?: number;
  rebenchmark_recommended?: boolean;
  [k: string]: unknown;
}

export type EvolutionStatus =
  | "detected" | "simulated" | "approved" | "applied" | "verified"
  | "rolled_back" | "rejected" | "failed";

export interface IntelEvolutionDTO {
  proposal_id: string;
  created_at: number;
  kind: "scoring_policy" | "system_detection" | string;
  applicable: boolean;
  status: EvolutionStatus;
  title: string;
  description: string;
  target: string;
  provenance: string;
  risk?: { level?: string; reasons?: string[] };
  expected?: { basis?: string; [k: string]: unknown };
  simulation?: { basis?: string; verdict?: string; [k: string]: unknown };
  validation?: { aegis_verdict?: string; aegis_reason?: string; human_required?: boolean };
  verification?: { status?: string; [k: string]: unknown };
  realized?: { basis?: string; success_rate_delta?: number | null; [k: string]: unknown };
  history?: Array<{ at: number; from: string | null; to: string; by: string; note: string }>;
  payload?: Record<string, unknown>;
}

export interface IntelOverviewDTO {
  active: { model: string | null; runtime: string | null; num_ctx: number | null; source: string | null; state: string };
  vram: { free_mb: number | null; total_mb: number | null; basis: IntelBasis };
  policy: { version: number; weights: Record<string, number>; provenance: string };
  calibration: IntelCalibrationDTO;
  routing_health: {
    decisions_with_outcome?: number;
    evaluable?: number;
    with_regret?: number;
    regret_rate?: number | null;
    success_rate?: number | null;
    override_rate?: number | null;
    by_kind?: Record<string, number>;
    by_basis?: Record<string, number>;
  };
  learning_trend: IntelTrendBucketDTO[];
  recent_decisions: IntelDecisionSummaryDTO[];
  drift_alerts: IntelDriftDTO[];
  evolution: { by_status: Record<string, number>; pending_approval: IntelEvolutionDTO[] };
  counts: { decisions: number; relations: number };
}

export interface IntelCapabilityDTO {
  id: string;
  kind: "skill" | "tool";
  name: string;
  provider: string;
  available: boolean;
  family?: string;
  description?: string;
  context_cost_tokens: number;
  context_cost_basis: string;
  risk: string | null;
  risk_basis: string;
  success_rate: number | null;
  latency_ms: number | null;
  evidence: Record<string, unknown>;
}

export interface IntelCapabilitiesDTO {
  skills: IntelCapabilityDTO[];
  tools: IntelCapabilityDTO[];
  totals: { skills: number; tools: number; tools_context_tokens: number; skills_context_tokens: number };
  not_measured: string[];
}

export interface IntelShadowDTO {
  policy: { enabled: boolean; sample_rate: number; max_per_hour: number; max_per_day: number; timeout_s: number };
  eligibility: { enabled: boolean; under_budget: boolean; machine_idle: boolean; busy: boolean };
  runs: Array<Record<string, unknown>>;
  experimental: true;
}

export type EvolutionAction = "simulate" | "validate" | "approve" | "reject" | "apply" | "verify" | "rollback";

const post = (body: unknown = {}): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const intelligenceClient = {
  overview: () => fetchJSON<IntelOverviewDTO>("/intelligence/overview"),
  decisions: (params: { limit?: number; model?: string; judged?: boolean } = {}) => {
    const qs = new URLSearchParams();
    if (params.limit) qs.set("limit", String(params.limit));
    if (params.model) qs.set("model", params.model);
    if (params.judged) qs.set("judged", "true");
    return fetchJSON<{ decisions: IntelDecisionSummaryDTO[]; total: number }>(
      `/intelligence/decisions?${qs.toString()}`,
    );
  },
  decision: (id: string) =>
    fetchJSON<IntelDecisionDetailDTO>(`/intelligence/decisions/${encodeURIComponent(id)}`),
  calibration: () => fetchJSON<IntelCalibrationDTO>("/intelligence/calibration"),
  routingHealth: () =>
    fetchJSON<Record<string, unknown> & { trend: IntelTrendBucketDTO[] }>("/intelligence/routing-health"),
  measures: (model = "") =>
    fetchJSON<{ measures: Array<Record<string, unknown>>; basis: "MEASURED" }>(
      `/intelligence/measures?model=${encodeURIComponent(model)}`,
    ),
  drift: () => fetchJSON<{ drifts: IntelDriftDTO[] }>("/intelligence/drift"),
  driftScan: () => fetchJSON<{ detected: IntelDriftDTO[] }>("/intelligence/drift/scan", post()),
  driftAck: (id: string, by: string, note = "") =>
    fetchJSON<IntelDriftDTO>(`/intelligence/drift/${encodeURIComponent(id)}/acknowledge`, post({ by, note })),
  policy: () =>
    fetchJSON<{ active: Record<string, unknown>; history: Array<Record<string, unknown>> }>("/intelligence/policy"),
  proposePolicy: (weights: Record<string, number>, reason: string, by: string) =>
    fetchJSON<IntelEvolutionDTO>("/intelligence/policy/propose", post({ weights, reason, by })),
  evolution: (status = "") =>
    fetchJSON<{ proposals: IntelEvolutionDTO[]; statuses: EvolutionStatus[] }>(
      `/intelligence/evolution?status=${encodeURIComponent(status)}`,
    ),
  evolutionGet: (id: string) =>
    fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${encodeURIComponent(id)}`),
  detectFromRegret: () =>
    fetchJSON<{ proposal: IntelEvolutionDTO | null; reason: string | null }>(
      "/intelligence/evolution/detect-from-regret", post(),
    ),
  // Un chemin littéral par geste : la garde `test_pas_de_backend_orphelin`
  // lit les gabarits, et un segment `${action}` ne nomme aucune route.
  evolutionAction: (id: string, action: EvolutionAction, body: Record<string, unknown> = {}) => {
    const p = encodeURIComponent(id);
    const gestes: Record<EvolutionAction, () => Promise<IntelEvolutionDTO>> = {
      simulate: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/simulate`, post(body)),
      validate: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/validate`, post(body)),
      approve: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/approve`, post(body)),
      reject: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/reject`, post(body)),
      apply: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/apply`, post(body)),
      verify: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/verify`, post(body)),
      rollback: () => fetchJSON<IntelEvolutionDTO>(`/intelligence/evolution/${p}/rollback`, post(body)),
    };
    return gestes[action]();
  },
  capabilities: (refresh = false) =>
    fetchJSON<IntelCapabilitiesDTO>(`/intelligence/capabilities?refresh=${refresh}`),
  shadow: () => fetchJSON<IntelShadowDTO>("/intelligence/shadow"),
  shadowConfig: (config: Partial<IntelShadowDTO["policy"]>) =>
    fetchJSON<{ policy: IntelShadowDTO["policy"] }>("/intelligence/shadow/config", post(config)),
  shadowRun: (decision_id: string, model: string) =>
    fetchJSON<Record<string, unknown>>("/intelligence/shadow/run", post({ decision_id, model })),
};
