import type { Mission, MissionGraph, MissionReport } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Missions ─────────────────────────────────────────
/** GET /api/v1/missions returns `mission_id` and a bare `progress` number
 *  (0-100); GET /api/v1/missions/{id} returns the same `mission_id` but a
 *  `progress` *object* (`{total, completed, progress_pct, ...}` — see
 *  backend/mission/dependency_resolver.py) plus `description`/`created_at`,
 *  which the list endpoint omits entirely. Every mission therefore had
 *  `id === undefined` (MissionCenter read `.id`, never `.mission_id`) —
 *  every row shared the same React key, and `.find(m => m.id === selected)`
 *  always matched the first mission regardless of which one was clicked.
 *  This normalises both shapes onto the one `Mission` type. */
function toMission(raw: Record<string, any>): Mission {
  const progress = raw.progress;
  const progressIsDetail = progress && typeof progress === "object";
  return {
    ...raw,
    id: raw.id ?? raw.mission_id,
    progress: progressIsDetail ? progress.progress_pct ?? 0 : progress ?? 0,
    node_count: progressIsDetail ? progress.total : raw.nodes,
    completed_nodes: progressIsDetail ? progress.completed : undefined,
    // MissionStatus (types/hermes.ts) is declared uppercase; the backend's
    // MissionStatus enum values are lowercase ("running", "validated", ...).
    // Without this, every status-keyed lookup (statusBadge, disabled-state
    // checks) silently missed on every mission.
    status: String(raw.status ?? "").toUpperCase(),
  } as Mission;
}

/** Les routes de mission signalent un refus par `{"error": "..."}` en 200
 *  (mission introuvable, statut qui interdit l'action). Sans cette
 *  lecture, « Démarrer » sur une mission refusée ne montrait rien : la
 *  mutation réussissait, sur un refus. */
function refusEnErreur<T>(corps: T): T {
  const erreur = (corps as { error?: unknown } | null)?.error;
  if (typeof erreur === "string" && erreur) throw new Error(erreur);
  return corps;
}

export const missionsClient = {
  list: () =>
    fetchJSON<unknown>("/missions")
      .then((d) => unwrap<Record<string, any>>(d, "missions"))
      .then((rows) => rows.map(toMission)),
  get: (id: string) => fetchJSON<Record<string, any>>(`/missions/${id}`).then(toMission),
  create: (data: Partial<Mission>) =>
    fetchJSON<Mission>("/missions", { method: "POST", body: JSON.stringify(data) }).then(refusEnErreur),
  graph: (id: string) => fetchJSON<MissionGraph>(`/missions/${id}/graph`),
  progress: (id: string) => fetchJSON<{ progress: number; completed: number; total: number }>(
    `/missions/${id}/progress`
  ),
  start: (id: string) => fetchJSON<Mission>(`/missions/${id}/start`, { method: "POST" }).then(refusEnErreur),
  pause: (id: string) => fetchJSON<Mission>(`/missions/${id}/pause`, { method: "POST" }).then(refusEnErreur),
  resume: (id: string) => fetchJSON<Mission>(`/missions/${id}/resume`, { method: "POST" }).then(refusEnErreur),
  cancel: (id: string) => fetchJSON<Mission>(`/missions/${id}/cancel`, { method: "POST" }).then(refusEnErreur),
  report: (id: string) => fetchJSON<MissionReport>(`/missions/${id}/report`),
};
