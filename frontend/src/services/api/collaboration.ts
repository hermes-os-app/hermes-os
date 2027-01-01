import type { CollaborationMessage, Delegation } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Collaboration ────────────────────────────────────
export const collaborationClient = {
  messages: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params) : "";
    // {messages, total} envelope. Typed as a bare array, this crashed the Agent
    // Center on `messages.slice is not a function` — and because the crash
    // escaped the Center, it took the whole Cockpit shell down with it (R-004).
    return fetchJSON<unknown>(`/collaboration/messages${qs}`)
      .then((d) => unwrap<CollaborationMessage>(d, "messages"));
  },
  delegate: (data: Partial<Delegation>) =>
    fetchJSON<Delegation>("/collaboration/delegate", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  review: (data: { task_id: string; reviewer_agent: string }) =>
    fetchJSON<{ status: string }>("/collaboration/review", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  history: (mission_id?: string) => {
    const qs = mission_id ? "?mission_id=" + mission_id : "";
    return fetchJSON<unknown>(`/collaboration/history${qs}`)
      .then((d) => unwrap<CollaborationMessage>(d, "messages"));
  },
};
