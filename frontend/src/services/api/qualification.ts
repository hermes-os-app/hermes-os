import { fetchJSON } from "./base";

// ── Qualification des modèles (benchmarks publics, rôles, attribution) ──
// Miroir de backend/benchmark_suite/qualif/routes.py. Les formes restent
// lâches là où le backend sérialise un agrégat propre à chaque benchmark :
// l'interface ne recalcule rien, elle affiche ce qui a été mesuré.

export type QualifNiveau = "quick" | "role_qualification" | "deep_audit";
export type QualifMode = "direct_llama_cpp" | "hermes_agent" | "classifieur_natif" | "harnais_tiers";

export interface QualifDisponibiliteDTO {
  statut: "disponible" | "non_applicable" | "bloque" | "indisponible";
  raisons: string[];
  avertissements: string[];
}

export interface QualifExigenceDTO {
  cle: string; preuve: string; metrique: string; mode: string | null;
  min: number | null; max: number | null; min_items: number; niveau: QualifNiveau;
  optionnelle: boolean; justification: string; sous_ensemble: string | null;
}

export interface QualifRoleDTO {
  id: string; nom: string; famille: string; description: string;
  types_modele: string[]; exigences: QualifExigenceDTO[]; quick: string[];
  roles_config: string[]; historique: boolean; fraicheur_jours: number;
}

export interface QualifBenchmarkDTO {
  id: string; nom: string; famille: string; version: string; source: string;
  licence: { code?: string; donnees?: string; statut?: string; note?: string };
  licence_acceptee: { raison: string; le: string } | null;
  modes: Record<string, { supporte: boolean; raison: string; harnais: string }>;
  metriques: string[];
  sous_ensembles: Record<string, { items: number | null; selection: string; officiel: boolean }>;
  adaptateur: string;
  preparation_etat?: {
    besoin_preparation: boolean; pret: boolean; docker_requis: boolean;
    environnement?: { nom: string; pret: boolean }; depot?: { pret: boolean }; donnees?: { pret: boolean };
  };
  disponibilite?: Record<string, QualifDisponibiliteDTO>;
}

export interface QualifModeleDTO {
  tag: string; type: string; runtime: Record<string, unknown>; contexte_servi: number | null;
}

export interface QualifExecutionPrevueDTO {
  cle: string; benchmark: string; mode: QualifMode; niveau: QualifNiveau;
  exigences: { role: string; cle: string }[];
  disponibilite: QualifDisponibiliteDTO;
  budget_s: number; budget_item_s: number;
  duree_estimee_s: number | null; estimation_base: number;
  items: number | null; officiel: boolean; jouable: boolean;
}

export interface QualifPlanDTO {
  modele: string; type_modele: string; niveau: QualifNiveau; roles: string[];
  roles_non_applicables: { role: string; raison: string }[];
  executions: QualifExecutionPrevueDTO[];
  exclusions: { benchmark?: string; mode?: string; role?: string; exigence?: string;
    statut: string; raisons: string[]; roles?: string[] }[];
  budget_campagne_s: number; duree_estimee_s: number | null; jouables: number;
}

export interface QualifExecutionDTO {
  id: string; campagne_id: string; modele: string; benchmark: string;
  benchmark_version: string; mode: QualifMode; niveau: QualifNiveau; statut: string;
  officiel: boolean; items_empreinte: string; items_prevus: number;
  runtime: Record<string, unknown>; runner: Record<string, unknown>;
  licence: Record<string, unknown>; agregat: Record<string, unknown>;
  bail: Record<string, unknown>; raison: string; erreur: string;
  debut: number | null; fin: number | null;
}

export interface QualifCampagneDTO {
  id: string; modele: string; niveau: QualifNiveau; statut: string;
  roles: string[]; modes: string[]; plan: Partial<QualifPlanDTO>; options: Record<string, unknown>;
  protocole: string; catalogue_empreinte: string; origine: string; erreur: string;
  cree_le: number; fini_le: number | null; executions?: QualifExecutionDTO[];
}

export interface QualifActiveDTO {
  campagne_id: string; modele: string; niveau: QualifNiveau; debut: number;
  execution: string | null; item: string | null; faites: number; a_faire: number;
}

export interface QualifItemDTO {
  item_id: string; categorie: string; issue: string; score: number | null;
  modele_execute: string | null; sortie: string; detail: Record<string, unknown>;
  trace: unknown[]; mesures: Record<string, unknown>; artefacts: unknown[];
  erreur: string; duree_s: number | null;
}

export interface QualifVerdictExigenceDTO {
  cle: string; preuve: string; metrique: string; mode: string | null;
  seuil: { min: number | null; max: number | null; source: string };
  optionnelle: boolean; statut: string; valeur: number | null; n_items: number | null;
  execution_id: string | null; campagne_id: string | null; mesure_le: number | null;
  niveau_preuve: string | null; mode_preuve: string | null; raisons: string[]; justification: string;
  ecartees: number;
}

export interface QualifVerdictRoleDTO {
  modele: string; role: string; etat: string; exigences: QualifVerdictExigenceDTO[];
  raisons: string[]; avertissements: string[]; provisoire: boolean;
}

export interface QualifLancementDTO {
  modele: string; niveau: QualifNiveau; roles?: string[]; modes?: QualifMode[];
  /** Benchmarks joués seuls, sans passer par un rôle : les rôles sont alors ignorés. */
  benchmarks?: string[];
  budget_campagne_s?: number; confirmer_audit_approfondi?: boolean;
}


/** Une exigence d'un rôle, telle que le verdict l'a lue. */
export interface QualifExigenceResumeDTO {
  cle: string;
  statut: string;
  valeur: number | null;
  seuil_min: number | null;
  seuil_max: number | null;
  optionnelle: boolean;
  niveau_preuve: string | null;
}

/** Un (modèle, rôle) ramené à ce qu'un écran affiche d'un coup d'œil.
 *  `score` = part des exigences obligatoires MESURÉES qui sont satisfaites, sur
 *  100 ; `null` si aucune n'est mesurée — jamais 0 pour « pas mesuré ». */
export interface QualifRoleResumeDTO {
  etat: string;
  score: number | null;
  satisfaites: number;
  mesurees: number;
  exigences: number;
  /** Écart moyen au-dessus du seuil minimal des exigences satisfaites. */
  marge: number | null;
  raisons: string[];
  avertissements: string[];
  exigences_detail: QualifExigenceResumeDTO[];
}

export interface QualifClassementDTO {
  modele: string;
  qualifies: number;
  disqualifies: number;
  mesures: number;
  applicables: number;
  score_moyen: number | null;
}

export interface QualifSyntheseDTO {
  success: boolean;
  roles: string[];
  modeles: Record<string, Record<string, QualifRoleResumeDTO>>;
  classement: QualifClassementDTO[];
  /** Type de tâche → rôle de qualification qui y répond. */
  taches: Record<string, string>;
  provisoire: boolean;
}

export const qualificationClient = {
  catalogue: (modele = "") => fetchJSON<{
    success: boolean; benchmarks: QualifBenchmarkDTO[]; roles: QualifRoleDTO[];
    affectation_config: Record<string, string[]>; provisoire: boolean; empreinte: string;
    niveaux: QualifNiveau[]; modes: QualifMode[];
  }>(`/models/qualification/catalogue${modele ? `?modele=${encodeURIComponent(modele)}` : ""}`),
  modeles: () => fetchJSON<{ success: boolean; modeles: QualifModeleDTO[] }>(`/models/qualification/modeles`),
  plan: (corps: QualifLancementDTO) => fetchJSON<{ success: boolean; plan: QualifPlanDTO }>(
    `/models/qualification/plan`, { method: "POST", body: JSON.stringify(corps) }),
  demarrer: (corps: QualifLancementDTO) => fetchJSON<{ success: boolean; campagne_id: string }>(
    `/models/qualification/campagnes`, { method: "POST", body: JSON.stringify(corps) }),
  active: () => fetchJSON<{ success: boolean; active: QualifActiveDTO | null }>(`/models/qualification/campagnes/active`),
  annuler: (cid: string) => fetchJSON<{ success: boolean }>(
    `/models/qualification/campagnes/${encodeURIComponent(cid)}/annuler`, { method: "POST" }),
  campagnes: (modele = "") => fetchJSON<{ success: boolean; campagnes: QualifCampagneDTO[] }>(
    `/models/qualification/campagnes${modele ? `?modele=${encodeURIComponent(modele)}` : ""}`),
  campagne: (cid: string) => fetchJSON<{ success: boolean; campagne: QualifCampagneDTO }>(
    `/models/qualification/campagnes/${encodeURIComponent(cid)}`),
  execution: (eid: string) => fetchJSON<{ success: boolean; execution: QualifExecutionDTO; items: QualifItemDTO[] }>(
    `/models/qualification/executions/${encodeURIComponent(eid)}`),
  comparer: (ids: string[]) => fetchJSON<{
    success: boolean; comparable: boolean; ecarts: string[]; executions: QualifExecutionDTO[];
  }>(`/models/qualification/comparer?ids=${ids.map(encodeURIComponent).join(",")}`),
  roles: (modele: string) => fetchJSON<{ success: boolean; verdicts: QualifVerdictRoleDTO[] }>(
    `/models/qualification/roles?modele=${encodeURIComponent(modele)}`),
  matrice: () => fetchJSON<{
    success: boolean; roles: string[]; provisoire: boolean;
    modeles: Record<string, Record<string, { etat: string; raisons: string[]; avertissements: string[] }>>;
  }>(`/models/qualification/matrice`),
  synthese: () => fetchJSON<QualifSyntheseDTO>(`/models/qualification/synthese`),
  accepterLicence: (bench: string, raison: string) => fetchJSON<{ success: boolean }>(
    `/models/qualification/licences/${encodeURIComponent(bench)}`, { method: "POST", body: JSON.stringify({ raison }) }),
  retirerLicence: (bench: string) => fetchJSON<{ success: boolean }>(
    `/models/qualification/licences/${encodeURIComponent(bench)}`, { method: "DELETE" }),
  poserSeuil: (corps: { role: string; cle: string; valeur: number; raison: string }) =>
    fetchJSON<{ success: boolean }>("/models/qualification/seuils", { method: "POST", body: JSON.stringify(corps) }),
  preparer: (bench: string) => fetchJSON<{ success: boolean; statut: string }>(
    `/models/qualification/preparation/${encodeURIComponent(bench)}`, { method: "POST" }),
  preparation: (bench: string) => fetchJSON<{
    success: boolean; etat: Record<string, unknown>;
    tache: { statut: string; journal: string[]; erreur?: string } | null;
  }>(`/models/qualification/preparation/${encodeURIComponent(bench)}`),
};
