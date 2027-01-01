import type { SystemHealth } from "@/types/hermes";
import { refusDe } from "../erreur-api";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** Pull the array out of a `{ key: [...] , total: n }` envelope.
 *
 *  Most Hermes list endpoints wrap their payload — `/agents` returns
 *  `{agents, total}`, `/tools` returns `{tools, count, stats}` and so on — but
 *  these client methods were typed as returning a bare array. Nothing caught it
 *  because the Cockpit could not reach the backend at all (the shipped
 *  `.env.local.example` omitted the `/api/v1` prefix and CORS only allowed port
 *  3000), so every call failed and the components fell back to `[]`. With
 *  connectivity restored the Dashboard crashed outright on
 *  `missions.filter is not a function`.
 *
 *  Tolerates a bare array too, so an endpoint that is already unwrapped — or is
 *  changed to be — keeps working.
 */
export function unwrap<T>(payload: unknown, key: string): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (payload && typeof payload === "object") {
    const inner = (payload as Record<string, unknown>)[key];
    if (Array.isArray(inner)) return inner as T[];
  }
  return [];
}

export async function fetchJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });
  if (!res.ok) throw await refusDe(res);
  return res.json();
}

/** Réponse réelle de GET /api/v1/system/health (ServiceHealthProbe).
 *  Documentée ici parce qu'elle ne ressemble pas au type SystemHealth que
 *  le Cockpit manipule : statuts en minuscules, sous-systèmes sous `detail`,
 *  ni version ni uptime. La normalisation est faite ci-dessous. */
interface SubsystemHealthWire {
  status?: string;
  detail?: string;
}
export interface SystemHealthWire {
  status?: string;
  services?: number;
  by_status?: Record<string, number>;
  unhealthy?: string[];
  silent?: string[];
  detail?: Record<string, SubsystemHealthWire>;
}
export interface RootHealthWire {
  status?: string;
  uptime_seconds?: number;
}

export const normaliseStatus = (s: string | undefined): SystemHealth["status"] => {
  const v = (s ?? "").toLowerCase();
  if (v === "healthy" || v === "ok") return "HEALTHY";
  if (v === "degraded") return "DEGRADED";
  if (v === "unhealthy" || v === "error" || v === "failed") return "UNHEALTHY";
  // "unknown" et tout statut non prévu : ne pas mentir en annonçant HEALTHY.
  return "DEGRADED";
};
