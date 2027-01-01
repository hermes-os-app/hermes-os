/** Dérivations pures du râtelier de modèles : rien n'est inventé ici, tout
 *  vient de `/system/models` (catalogue llama.cpp + rôles) et de
 *  `/runtime/resources` (occupation physique mesurée). */
import { vramLibre, vramMesuree, vramOccupee } from "@/lib/format";
import type { SystemModelDTO, SystemModelRoleDTO } from "@/services/client";

export interface LigneModele {
  tag: string;
  moteur: "llama.cpp" | "Ollama";
  /** Empreinte mesurée à la fenêtre servie ; `null` = non mesurée (jamais 0). */
  gio: number | null;
  fenetre: number | null;
  kv: string | null;
  raisonnement: string;
  roles: string[];
  loaded: boolean;
  vision: boolean;
  /** Il tourne sur le processeur : il n'occupe pas la carte, et ne s'en décharge pas. */
  processeur: boolean;
  /** Présent pour un modèle du catalogue llama.cpp : porte les réglages. */
  modele: SystemModelDTO | null;
  alias: string | null;
}

/** Une fenêtre, dite comme dans le nom du modèle : 262144 s'appelle « 262 k » partout (« 256k » à côté de « Gyro · 262 k »
 *  faisait croire à deux réglages), 65536 s'appelle « 64 k ». */
export function fenetre(n: number | null): string {
  if (n == null) return "—";
  if (n >= 1_000_000) return `${Math.floor(n / 1_000_000)} M`;
  if (n >= 100_000) return `${Math.floor(n / 1000)} k`;
  return n >= 1024 ? `${Math.round(n / 1024)} k` : String(n);
}

export function raisonnement(m: Pick<SystemModelDTO, "thinking_control" | "reasoning_efforts">): string {
  const base = m.thinking_control === "switch" ? "on/off" : m.thinking_control === "model" ? "autonome" : "—";
  return m.reasoning_efforts?.length ? `${base} · ${m.reasoning_efforts[m.reasoning_efforts.length - 1]}` : base;
}

/** Une ligne par modèle du catalogue llama.cpp, puis par modèle Ollama qui
 *  sert un rôle (reranker, ocr, embedding, résumé) : ceux-là n'ont pas de
 *  fenêtre ni de KV déclarés, et le disent par un tiret. Tri : place prise,
 *  décroissante ; un modèle non mesuré passe après ceux qui le sont. */
export function lignesDuRatelier(models: SystemModelDTO[], roles: SystemModelRoleDTO[]): LigneModele[] {
  const parModele = new Map<string, string[]>();
  for (const r of roles) parModele.set(r.model, [...(parModele.get(r.model) ?? []), r.role]);
  const catalogue = new Set(models.map((m) => m.tag));

  const llama: LigneModele[] = models.map((m) => ({
    tag: m.tag, moteur: "llama.cpp", gio: m.vram_gb, fenetre: m.num_ctx_applied ?? m.context_max,
    kv: `${m.kv_applied.ctk}/${m.kv_applied.ctv}`, raisonnement: raisonnement(m),
    roles: parModele.get(m.tag) ?? m.roles, loaded: m.loaded, vision: m.vision, processeur: m.vram_gb === 0, modele: m, alias: m.label,
  }));

  const vus = new Set<string>();
  const ollama: LigneModele[] = [];
  for (const r of roles) {
    if (!r.model || catalogue.has(r.model) || vus.has(r.model)) continue;
    vus.add(r.model);
    ollama.push({
      tag: r.model, moteur: "Ollama", gio: r.vram_gb, fenetre: null, kv: null, raisonnement: "—",
      roles: parModele.get(r.model) ?? [], loaded: r.loaded, vision: false, processeur: !!r.processeur, modele: null, alias: null,
    });
  }

  const ordre = (a: LigneModele, b: LigneModele) =>
    Number(b.loaded) - Number(a.loaded) || (b.gio ?? -1) - (a.gio ?? -1) || a.tag.localeCompare(b.tag);
  return [...llama.sort(ordre), ...ollama.sort(ordre)];
}

export interface CarteMemoire {
  totalGio: number;
  /** `null` quand la carte n'a pas été lue : on ne dessine pas une carte vide. */
  occupeGio: number | null;
  libreGio: number | null;
  pctOccupe: number | null;
  pctLibre: number | null;
}

export function carteMemoire(gpu: {
  vram_total_bytes: number; vram_used_bytes: number; vram_free_bytes: number;
  available: boolean; occupation_mesuree?: boolean;
} | null | undefined): CarteMemoire | null {
  if (!gpu || !gpu.available || !gpu.vram_total_bytes) return null;
  const total = gpu.vram_total_bytes;
  const occ = vramOccupee(gpu);
  const lib = vramLibre(gpu);
  const gio = (b: number | null) => (b == null ? null : b / 1024 ** 3);
  return {
    totalGio: total / 1024 ** 3,
    occupeGio: gio(occ),
    libreGio: gio(lib),
    pctOccupe: vramMesuree(gpu) && occ != null ? (occ / total) * 100 : null,
    pctLibre: vramMesuree(gpu) && lib != null ? (lib / total) * 100 : null,
  };
}

export const gioFr = (n: number | null | undefined, d = 1) =>
  n == null || !Number.isFinite(n) ? "non mesuré" : n.toFixed(d).replace(".", ",");
