import { fetchJSON } from "./base";

// ── Model Intelligence (HOS-060) ──────────────────────────
// model-intelligence-center.tsx rendered MOCK_MODELS and MOCK_DECISIONS while
// these endpoints served six real models and real routing decisions.

export interface ModelIntelligenceDTO {
  success: boolean;
  data: {
    total_models: number;
    total_runs: number;
    average_success_rate: number | null;
    measured_models?: number;
    models: Record<string, unknown>[];
  };
}

export interface ModelRankingEntryDTO {
  model_id: string;
  name: string;
  score: number;
  parameters_b: number;
  vram_mb: number;
  tps: number;
  success_rate: number;
  tags: string[];
}

/** Une mesure réelle sur un axe : le verdict, sa note, et de quoi la
 *  justifier. `score` vaut null quand l'axe ne se juge pas en pourcentage
 *  (le code rend un palier atteint, pas un taux). */
export interface BenchAxisDTO {
  score: number | null;
  verdict: string;
  detail: Record<string, unknown>;
  measured_at: number;
  runtime_version: string;
}

export interface BenchCatalogueEntryDTO {
  model: string;
  measured_at: number;
  axes: Record<string, BenchAxisDTO>;
  /** Note sur 100 par axe. `null` = axe non mesuré — à ne jamais afficher
   *  comme un zéro, sinon un modèle jamais testé passe pour mauvais. */
  notes: Record<string, number | null>;
}

export interface BenchCatalogueDTO {
  success: boolean;
  axes: string[];
  models: BenchCatalogueEntryDTO[];
  total: number;
}

/** GET/POST /models/catalogue/campagne (2026-10-09) — `actif: false` sans
 *  autre champ quand aucune campagne n'a jamais tourné dans ce processus. */
export interface CampagneCatalogueDTO {
  success: boolean;
  actif?: boolean;
  campagne_id?: string;
  model?: string;
  mode?: string;
  a_faire?: string[];
  fait?: string[];
  role_en_cours?: string | null;
  run_id_en_cours?: string | null;
  statut?: "en_cours" | "terminee" | "annulee" | "echouee";
  erreur?: string | null;
}

export interface ModelDecisionDTO {
  model_id: string;
  model_name: string;
  runtime: string;
  quantization: string;
  confidence: number;
  reason: string;
  estimated_latency_ms: number;
  estimated_tps: number;
  estimated_vram_mb: number;
  alternatives: { model_id: string; name: string; score: number; reason: string }[];
}

// OpenRouter free-model cloud escalation (HOS-066C) — read-only status:
// whether a key is configured, whether Aegis authorizes it *right now* at
// the current autonomy level, and the real cached catalogue/quota state.
export interface CloudStatusDTO {
  success: boolean;
  configured: boolean;
  authorized: boolean;
  message: string;
  catalog_size?: number;
  catalog_age_s?: number | null;
  quota_remaining?: number | null;
  quota_checked_age_s?: number | null;
  reserve_daily_requests?: number;
}

export interface ModelHistoryEntryDTO {
  model_id: string;
  model_name: string;
  runtime: string;
  confidence: number;
  reason: string;
  estimated_latency_ms: number;
}

export const modelIntelligenceClient = {
  models: () => fetchJSON<ModelIntelligenceDTO>("/models"),
  // limit=100 explicit (HOS-073): the route's own default silently
  // truncated to 5, hiding most registered models regardless of how many
  // were really available — explicit here so a future default change
  // can't quietly reintroduce that.
  ranking: () =>
    fetchJSON<{ success: boolean; models: ModelRankingEntryDTO[] }>("/models/ranking?limit=100"),
  performance: () => fetchJSON<ModelIntelligenceDTO>("/models/performance"),
  history: (limit = 50) =>
    fetchJSON<{ success: boolean; decisions: ModelHistoryEntryDTO[] }>(
      `/models/history?limit=${limit}`,
    ),
  // "task_description" is the documented/route-shape key; earlier code sent
  // "description", which the route silently dropped (HOS-071 Phase C) — the
  // route now accepts both, but new callers should use the documented name.
  recommend: (payload: { task_type?: string; task_description: string; max_vram_mb?: number }) =>
    fetchJSON<{ success: boolean; decision: ModelDecisionDTO }>("/models/recommend", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cloudStatus: () => fetchJSON<CloudStatusDTO>("/models/cloud/status"),
  // Le catalogue mesuré (HOS-108) — distinct de `ranking`, qui rend les
  // heuristiques du ModelProfiler. Ici, uniquement ce qui a été observé.
  catalogue: () => fetchJSON<BenchCatalogueDTO>("/models/catalogue"),
  // Diagnostic en lecture seule de ModelEvolutionAdapter — calculé
  // uniquement sur les données réelles d'exécution du ModelProfiler,
  // jamais sur les benchmarks simulés du BenchmarkScheduler.
  evolution: (threshold = 0.7) =>
    fetchJSON<{ success: boolean; underperforming: Record<string, unknown>[] }>(
      `/models/evolution?threshold=${threshold}`,
    ),
  // "Qui peut faire une tâche de cet axe" — classement mesuré, pas une
  // décision de routage.
  candidats: (axe: string, noteMinimale = 1) =>
    fetchJSON<{ success: boolean; axe: string; note_minimale: number; candidats: { model: string; note: number }[] }>(
      `/models/catalogue/candidats?axe=${encodeURIComponent(axe)}&note_minimale=${noteMinimale}`,
    ),
  /** Oublier une mesure devenue trompeuse après un changement de config —
   *  onglet Personnalisation (2026-10-09). `axe` omis = tout le modèle.
   *  Les deux chemins restent chacun un littéral plat (pas de template
   *  imbriqué) : `test_pas_de_backend_orphelin.py` ne franchit jamais un
   *  délimiteur de chaîne pour relier une route à son appelant. */
  oublierMesure: (model: string, axe?: string) =>
    fetchJSON<{ success: boolean; model: string; axe?: string; supprime: number | boolean }>(
      axe
        ? `/models/catalogue/${encodeURIComponent(model)}/${encodeURIComponent(axe)}`
        : `/models/catalogue/${encodeURIComponent(model)}`,
      { method: "DELETE" },
    ),
  /** Enchaîne les rôles de la Hermes Benchmark Suite qui nourrissent le
   *  catalogue (2026-10-09) — ceux déjà mesurés sont sautés sauf `force`.
   *  Un run lancé à la main depuis l'onglet Benchmark nourrit le même
   *  catalogue par le même chemin côté serveur (`BenchmarkEngine.
   *  _feed_catalogue`) : cette route n'est qu'un raccourci pour les
   *  lancer tous, jamais le seul moyen d'y arriver. */
  lancerCampagneCatalogue: (model: string, mode: "quick" | "full" = "quick", force = false) =>
    fetchJSON<CampagneCatalogueDTO>("/models/catalogue/campagne", {
      method: "POST",
      body: JSON.stringify({ model, mode, force }),
    }),
  campagneCatalogue: () => fetchJSON<CampagneCatalogueDTO>("/models/catalogue/campagne"),
  annulerCampagneCatalogue: () =>
    fetchJSON<{ success: boolean; annulee: boolean }>(
      "/models/catalogue/campagne/annuler", { method: "POST" }),
};
