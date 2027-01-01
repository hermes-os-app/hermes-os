/** Formes et gardes de ce que `/system/model-runtime` et
 *  `/system/execution-leases` servent. Les gardes sont reprises de l'ancien
 *  `ModelRuntimePanel` / `ExecutionLeasesPanel` : le garde de 2026-09-28
 *  exigeait `null` là où le backend OMET les champs propres à Ollama sur une
 *  entrée llama.cpp, et rejetait tout le panneau (« Invalid model runtime
 *  payload »). Un champ absent n'est pas un champ nul. */

import { nomModele } from "@/lib/noms";

export interface LoadedModel {
  name: string;
  size_vram_bytes?: number | null;
  size_bytes?: number | null;
  context_length: number | null;
  expires_at?: string | null;
  backend?: string;
  ctk?: string;
  ctv?: string;
  device?: string;
  flash_attn?: string;
  gpu_layers?: number;
  slots?: number;
  load_time_s?: number | null;
}

export interface RuntimePayload {
  ollama_url: string;
  reachable: boolean;
  parallelism: number;
  max_loaded_models: number | null;
  keep_alive: string;
  loaded_models: LoadedModel[];
  loaded_count: number;
  llamacpp?: { version: string | null; gpu_backend: string };
}

const rec = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;

function modeleCharge(v: unknown): v is LoadedModel {
  if (!rec(v)) return false;
  return typeof v.name === "string"
    && (v.size_vram_bytes == null || typeof v.size_vram_bytes === "number")
    && (v.size_bytes == null || typeof v.size_bytes === "number")
    && (v.context_length === null || typeof v.context_length === "number")
    && (v.expires_at == null || typeof v.expires_at === "string")
    && (v.backend === undefined || typeof v.backend === "string")
    && (v.ctk === undefined || typeof v.ctk === "string")
    && (v.ctv === undefined || typeof v.ctv === "string")
    && (v.device === undefined || typeof v.device === "string")
    && (v.flash_attn === undefined || typeof v.flash_attn === "string")
    && (v.gpu_layers === undefined || typeof v.gpu_layers === "number")
    && (v.slots === undefined || typeof v.slots === "number")
    && (v.load_time_s === undefined || v.load_time_s === null || typeof v.load_time_s === "number");
}

export function validerRuntime(v: unknown): v is RuntimePayload {
  if (!rec(v)) return false;
  const lc = v.llamacpp;
  return typeof v.reachable === "boolean"
    && typeof v.parallelism === "number"
    && typeof v.keep_alive === "string"
    && Array.isArray(v.loaded_models) && v.loaded_models.every(modeleCharge)
    && typeof v.loaded_count === "number"
    && (lc === undefined || (rec(lc) && (lc.version === null || typeof lc.version === "string") && typeof lc.gpu_backend === "string"));
}

export interface Bail {
  lease_id: string; source: string; model: string; runtime_id: string; reservation: string;
  decideur?: string; resource_bytes?: number | null; served_context?: number | null; implicite?: boolean; attente_s?: number;
}
export interface Refus { source: string; model: string; raison: string; a: number; servi_quand_meme?: boolean }
export interface EtatDesBaux {
  actifs: Bail[]; recents: Bail[]; refus: Refus[]; implicites: Record<string, number>; evictions: number;
}

const bail = (v: unknown): v is Bail =>
  rec(v) && typeof v.lease_id === "string" && typeof v.source === "string" && typeof v.model === "string"
  && typeof v.runtime_id === "string" && typeof v.reservation === "string";

export function validerBaux(v: unknown): v is EtatDesBaux {
  return rec(v) && Array.isArray(v.actifs) && v.actifs.every(bail) && Array.isArray(v.recents) && v.recents.every(bail)
    && Array.isArray(v.refus) && rec(v.implicites) && typeof v.evictions === "number";
}

/** « source, modèle : raison », une ligne par refus récent. */
export function refusDeBail(e: EtatDesBaux | undefined): string[] {
  return (e?.refus ?? []).map((r) => `${r.source}, ${nomModele(r.model)} : ${r.raison}${r.servi_quand_meme ? " (servi sans réservation)" : ""}`);
}

export function etiquetteContexte(v: number | null | undefined): string {
  if (v == null) return "non mesuré";
  if (v >= 1024 * 1024) return `${Math.round(v / (1024 * 1024))}M`;
  if (v >= 1024) return `${Math.round(v / 1024)}k`;
  return String(v);
}

/** La sortie de `llama-server --version` tient sur deux lignes ; la première dit la version. */
export function premiereLigne(s: string | null | undefined): string {
  return (s ?? "").split("\n")[0].replace(/^version:\s*/, "").trim() || "version non lue";
}
