import type { ResourceStatus } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Monitoring (P-001) ────────────────────────────────────

export const monitoringClient = {
  resources: () => fetchJSON<ResourceStatus>("/runtime/resources"),
  allocations: () =>
    fetchJSON<unknown>("/runtime/resources/allocations").then((d) =>
      unwrap<Record<string, unknown>>(d, "allocations")),
  runtimeEvents: (limit = 50) =>
    fetchJSON<unknown>(`/runtime/events?limit=${limit}`).then((d) =>
      unwrap<Record<string, unknown>>(d, "events")),
  intelligenceScores: () => fetchJSON<Record<string, unknown>>("/runtime/intelligence/scores"),
  recommendations: () =>
    fetchJSON<Record<string, unknown>>("/runtime/intelligence/recommendations"),
  executionStatistics: () => fetchJSON<Record<string, unknown>>("/execution/statistics"),
};
