import type { OhMyPiCapability, OhMyPiExecutionResult, OhMyPiStatus } from "@/types/hermes";
import { fetchJSON } from "./base";

// ── Oh My Pi ──────────────────────────────────────────
export const ohmypiClient = {
  // The endpoint wraps the payload in a "status" envelope, exactly like
  // /klaatcode/status does. This was typed as the bare inner object, so
  // every field read off it was undefined at runtime (R-002 P3).
  status: () => fetchJSON<{ status: OhMyPiStatus }>("/ohmypi/status"),
  execute: (data: {
    action: string;
    parameters?: Record<string, unknown>;
    agent_id?: string;
    mission_id?: string;
  }) =>
    fetchJSON<OhMyPiExecutionResult>("/ohmypi/execute", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
