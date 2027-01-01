import type { ExecutionStatistics, ExecutionSummary, MissionTimeline } from "@/types/hermes";
import { fetchJSON } from "./base";

// ── Execution ────────────────────────────────────────
// One row per real task execution (a mission node, driven through
// ExecutionController since HOS-069 — see execution_controller.py), not
// per mission. Real activity arrives here via Missions and the Factory.
export const executionClient = {
  list: () => fetchJSON<ExecutionSummary[]>("/execution"),
  pause: (id: string) =>
    fetchJSON<{ execution_id: string; paused: boolean }>(`/execution/${id}/pause`, { method: "POST" }),
  resume: (id: string) =>
    fetchJSON<{ execution_id: string; resumed: boolean }>(`/execution/${id}/resume`, { method: "POST" }),
  cancel: (id: string) =>
    fetchJSON<{ execution_id: string; cancelled: boolean }>(`/execution/${id}/cancel`, { method: "POST" }),
  timeline: (id: string) => fetchJSON<MissionTimeline>(`/execution/${id}/timeline`),
  statistics: () => fetchJSON<ExecutionStatistics>("/execution/statistics"),
};
