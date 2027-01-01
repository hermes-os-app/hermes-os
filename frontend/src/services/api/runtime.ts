import type { ResourceStatus, RuntimeInfo } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";
import type { LoadedModelDTO } from "./hermes-agent-bridge";

// ── Runtime ──────────────────────────────────────────
export const runtimeClient = {
  list: () => fetchJSON<unknown>("/runtimes").then((d) => unwrap<RuntimeInfo>(d, "runtimes")),
  get: (name: string) => fetchJSON<RuntimeInfo>(`/runtimes/${name}`),
  metrics: () => fetchJSON<Record<string, unknown>>("/runtimes/metrics"),
  // L'état des ressources est `/runtime/resources`. `/runtime/resources/status`
  // existe aussi (il répondait 404 avant d'être monté), mais il appelle
  // `check_thresholds`, qui *publie* des alertes : le sonder depuis un écran
  // fabriquerait des événements. Les seuils se lisent sur `/cockpit/overview`.
  resources: () => fetchJSON<ResourceStatus>("/runtime/resources"),
  pouls: () => fetchJSON<ResourceStatus>("/runtime/resources/pouls"),
  allocations: () => fetchJSON<Record<string, unknown>[]>("/runtime/resources/allocations"),
  release: (data: { resource_id: string }) =>
    fetchJSON<{ status: string }>("/runtime/resources/release", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  // POST /runtime/select n'existe pas côté backend (404). La méthode a été
  // retirée plutôt que laissée à pointer dans le vide (P-002 §7).
  // HOS-072: modèle(s) réellement chargés dans Ollama (/api/ps), et action
  // réelle pour en décharger un immédiatement — contrairement à
  // `allocations`/`release` ci-dessus, jamais alimentés par le vrai chemin
  // d'exécution (voir le docstring du module backend).
  loadedModels: () =>
    fetchJSON<{ success: boolean; models: LoadedModelDTO[] }>("/runtime/resources/loaded-models"),
  unloadModel: (model: string) =>
    fetchJSON<{ success: boolean; model?: string; error?: string }>("/runtime/resources/unload", {
      method: "POST",
      body: JSON.stringify({ model }),
    }),
};
