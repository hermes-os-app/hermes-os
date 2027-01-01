import type { EpisodicMemoryRecord } from "@/types/hermes";
import { fetchJSON } from "./base";

// ── Opérations (HOS-235) ──────────────────────────────────
//
// Ce que les jalons 5 à 16 ont produit, et que rien n'affichait :
// registre des runs, lignée, contrat, points de reprise, fournisseurs et
// leurs écarts, approbations et leurs portées, version installée et
// santé.
//
// **Le tri-état traverse jusqu'ici.** Chaque section arrive enveloppée
// dans un `Bloc<T>` qui distingue « la donnée » de « on n'a pas pu
// lire », et le client ne déballe pas : déballer forcerait l'appelant à
// inventer une valeur pour le cas indisponible, ce qui est exactement la
// façon dont un « on ne sait pas » devient un `0`.

/** Une section, ou la raison pour laquelle on ne sait pas.
 *
 *  `donnees: null` avec `disponible: false` n'est **pas** une donnée
 *  vide : c'est une absence de mesure, et l'interface doit les afficher
 *  différemment. */
export interface Bloc<T> {
  disponible: boolean;
  /** Le module Hermes d'où vient cette section. Affiché : une vue qui
   *  nomme ses sources rend une fabrication visible au relecteur. */
  source: string;
  donnees: T | null;
  raison?: string;
}

export interface RunWire {
  identifiant: string;
  mission: string;
  objectif: string;
  statut: string;
  /** `null` = aucun indice ne l'a démontrée. Différent de `"inconnue"`,
   *  qui veut dire qu'on a cherché sans trouver (HOS-225). */
  cause: string | null;
  raison: string;
  modele: string;
  runtime: string;
  fournisseur: string;
  agent: string;
  workspace: string;
  projet: string;
  tentative: number;
  parent: string | null;
  motif_de_reprise: string;
  jetons_entree: number;
  jetons_sortie: number;
  cout: number;
  cree_le: string;
  demarre_le: string | null;
  fini_le: string | null;
  contrat: boolean;
  /** Ce que le routeur a demandé vs ce qui a réellement servi, en JSON
   *  compact (HOS-242) — `""` tant que rien n'a tourné. Voir
   *  `backend/execution/mission_executor.py::_decision_en_json`. */
  decision: string;
  /** R-6 — comptabilité physique du run, en octets. `null` = non mesuré,
   *  jamais `0` (backend/runs/consommation.py). */
  vram_reservee_octets: number | null;
  vram_machine_debut_octets: number | null;
  vram_machine_pic_octets: number | null;
  /** `null` = attribution inconnue ; `false` = un autre run partageait la
   *  fenêtre, l'écart machine n'est attribuable à personne. */
  exclusif: boolean | null;
}

export interface CritereWire {
  identifiant: string;
  texte: string;
  genre: string;
  verificateur: string;
  etat: string;
}

export interface ContratWire {
  objectif: string;
  tenu: boolean;
  resume: string;
  criteres: CritereWire[];
  /** Séparés des violés : un critère invérifiable n'est pas un critère
   *  échoué, et les fondre ferait lire une ignorance comme un constat. */
  inverifiables: string[];
  violes: string[];
}

export interface CheckpointWire {
  identifiant: string;
  workspace: string;
  motif: string;
  mission: string;
  run: string;
  mecanisme: string;
  fichiers: number;
  cree_le: string;
  /** Sans l'état de mission, un point de reprise ne ramène que la
   *  moitié (HOS-223). */
  avec_etat: boolean;
}

/** Ce qu'une restauration ferait, ou vient de faire (HOS-291).
 *
 *  Les trois listes restent **séparées**, jamais fondues dans un
 *  compteur : `a_supprimer` est la seule des trois qui détruise du
 *  travail, et c'est celle que l'opérateur doit voir avant de décider. */
export interface ApercuCheckpointWire {
  checkpoint: string;
  workspace: string;
  a_restaurer: string[];
  a_recreer: string[];
  a_supprimer: string[];
  vide: boolean;
  resume: string;
  applique: boolean;
}

/** Le résultat d'une demande de restauration.
 *
 *  `restaure: false` avec `accord_a_decider: true` n'est **pas** une
 *  panne : `data_migration` est en validation obligatoire, donc le
 *  premier appel dépose une demande d'accord dans la file d'Aegis et
 *  attend qu'un humain la décide. Afficher « refusé » ici ferait cesser
 *  d'essayer au moment précis où le geste attendu est d'aller décider. */
export interface RestaurationWire {
  restaure: boolean;
  checkpoint: string;
  workspace?: string;
  verdict: string;
  motif: string;
  accord_a_decider: boolean;
  a_restaurer: string[];
  a_recreer: string[];
  a_supprimer: string[];
  etat_repris: boolean;
  etat_non_repris: string;
  resume?: string;
}

export interface FournisseurEtatWire {
  fournisseur: string;
  etat: string;
  dans_s: number;
  raison: string;
}

export interface FournisseursWire {
  configures: string[];
  /** Aucun fournisseur configuré est l'état **normal** : aucune clé
   *  n'est posée par défaut. Le dire évite de le lire comme une panne. */
  aucun_configure: boolean;
  etats: FournisseurEtatWire[];
}

export interface ApprobationWire {
  id: string;
  action_type: string;
  description: string;
  target_path: string | null;
  status: string;
  reason: string;
  requesting_agent: string;
  created_at: string;
  expires_at: string | null;
  expired: boolean;
  portee: string;
  portee_racine: string | null;
  usages_restants: number | null;
  discriminants: string | null;
}

export interface ApprobationsWire {
  en_attente: ApprobationWire[];
  /** Une ligne qui autorise un dossier entier ne se lit pas comme une
   *  qui autorise une action (HOS-224). */
  portees_vivantes: ApprobationWire[];
}

export interface ControleWire {
  nom: string;
  etat: "ok" | "echec" | "indisponible";
  detail: string;
  critique: boolean;
}

export interface InstallationWire {
  version_du_code: string;
  /** `null` = installation antérieure au versionnement. Ce n'est pas une
   *  erreur, et l'afficher comme telle serait faux (HOS-232). */
  version_installee: string | null;
  racine_d_etat: string;
  sante: { sain: boolean; controles: ControleWire[] };
}

export interface ApercuOperationsWire {
  runs: Bloc<{ en_cours: RunWire[]; nombre_en_cours: number }>;
  fournisseurs: Bloc<FournisseursWire>;
  approbations: Bloc<ApprobationsWire>;
  points_de_reprise: Bloc<CheckpointWire[]>;
  installation: Bloc<InstallationWire>;
}

export interface ReussiteWire {
  /** `false` = aucune tâche exécutée. Le taux est alors `null`, **pas
   *  zéro et surtout pas cent** : un agent qui n'a rien fait n'a ni
   *  réussi ni échoué (HOS-236). */
  mesure: boolean;
  taux: number | null;
  total: number;
  detail: string;
}

export interface ControlRoomWire {
  agent: string;
  /** `null` quand l'agent n'est pas au registre : une absence, pas un
   *  agent vide. */
  identite: Record<string, unknown> | null;
  connu: boolean;
  runs_en_cours: RunWire[];
  reussite: ReussiteWire;
  confiance: { score: number | null; niveau: string | null };
}

export const operationsClient = {
  runsDeLaMission: (mission: string) =>
    fetchJSON<Bloc<RunWire[]>>(
      `/operations/missions/${encodeURIComponent(mission)}/runs`),
  checkpoints: (workspace?: string) =>
    fetchJSON<Bloc<CheckpointWire[]>>(
      `/operations/checkpoints${workspace ? `?workspace=${encodeURIComponent(workspace)}` : ""}`),
  fournisseurs: () => fetchJSON<Bloc<FournisseursWire>>("/operations/fournisseurs"),
  approbations: () => fetchJSON<Bloc<ApprobationsWire>>("/operations/approbations"),
  installation: () => fetchJSON<Bloc<InstallationWire>>("/operations/installation"),
};

/** La moitié restauration des points de reprise (A-3, HOS-291).
 *
 *  Séparée d'`operationsClient` parce que le backend l'est : les routes
 *  d'`/operations` sont en lecture seule par contrat — une vue qui écrit
 *  devient un second chemin vers l'état — et la mutation vit sur son
 *  propre routeur. */
export const checkpointsClient = {
  apercu: (identifiant: string) =>
    fetchJSON<ApercuCheckpointWire>(
      `/checkpoints/${encodeURIComponent(identifiant)}/apercu`),
  restaurer: (identifiant: string, projectId?: string) =>
    fetchJSON<RestaurationWire>(
      `/checkpoints/${encodeURIComponent(identifiant)}/restaurer`, {
        method: "POST",
        body: JSON.stringify({ project_id: projectId ?? null }),
      }),
};


/** Explicabilité (HOS-064) — le chat y enregistre chaque décision de
 *  routage depuis le 2026-09-27 ; lue par « Pourquoi ce modèle ? ». */
export interface ExplicationDTO {
  success: boolean;
  decision_id: string;
  decision_type: string;
  decision: string;
  reason: string;
  confidence: number;
  alternatives: { name: string; reason: string; score: number; pros?: string[]; cons?: string[] }[];
}

export const explainabilityClient = {
  get: (id: string) => fetchJSON<ExplicationDTO>(`/explainability/${encodeURIComponent(id)}`),
};


/** Instantanés de l'état applicatif (tâches, runs) — §19.3. Restaurer
 *  écrase cet état : Aegis l'exige validé par un humain, la réponse dit
 *  `restored: false` avec le verdict tant que ce n'est pas le cas. */
export interface InstantaneDTO {
  id: string; created_at: string; reason: string; task_count: number; run_count: number;
  context?: Record<string, unknown>;
}
export interface ApercuRestaurationDTO {
  snapshot_id: string; tasks_restored: number;
  /** Identifiants des tâches concernées — des listes, pas des comptes. */
  tasks_overwritten: string[]; tasks_created: string[]; tasks_absent_from_snapshot: string[];
  runs_restored: number;
}
export interface RestaurationDTO {
  restored: boolean; snapshot_id: string; verdict: string; reason: string;
  tasks_restored: number; runs_restored: number;
}
export const snapshotsClient = {
  list: () => fetchJSON<InstantaneDTO[]>("/snapshots"),
  create: (reason: string) =>
    fetchJSON<InstantaneDTO>("/snapshots", { method: "POST", body: JSON.stringify({ reason }) }),
  preview: (id: string) => fetchJSON<ApercuRestaurationDTO>(`/snapshots/${encodeURIComponent(id)}/preview`),
  restore: (id: string) =>
    fetchJSON<RestaurationDTO>(`/snapshots/${encodeURIComponent(id)}/restore`, { method: "POST", body: JSON.stringify({}) }),
};


/** Moteur de reprise du runtime (incidents, politiques) — routes
 *  /runtime/recovery/*, sans interface jusqu'au 2026-09-27. */
export interface EtatRepriseDTO {
  status?: string; total_incidents?: number; total_attempts?: number; active_attempts?: number;
  successful_attempts?: number; failed_attempts?: number; policies?: number; error?: string;
}
export interface TentativeRepriseDTO {
  attempt_id: string; incident_id: string; status: string; actions_count: number;
  results: { action_type: string; success: boolean; message: string; duration_ms: number }[];
  started_at: string | null; completed_at: string | null; errors: string[];
}
export const recoveryClient = {
  status: () => fetchJSON<EtatRepriseDTO>("/runtime/recovery/status"),
  history: () => fetchJSON<{ attempts: TentativeRepriseDTO[]; total: number }>("/runtime/recovery/history?limit=20"),
  retry: (incidentId: string) =>
    fetchJSON<{ success: boolean; reason?: string }>(`/runtime/recovery/${encodeURIComponent(incidentId)}/retry`, { method: "POST" }),
};


/** Modèles de mission du planificateur (web_app, api_service, cli_tool…). */
export interface ModeleMissionDTO {
  template_id: string; name: string; description: string; task_count: number; tags: string[];
}
export const plannerClient = {
  templates: () => fetchJSON<{ templates: ModeleMissionDTO[] }>("/planner/templates").then((d) => d.templates),
};


/** Mémoire d'un projet, groupée par nature (§12) — ce qu'un agent lit
 *  avant de travailler sur ce projet. */
export interface MemoireProjetDTO {
  project_id: string;
  by_type: Record<string, EpisodicMemoryRecord[]>;
  other: EpisodicMemoryRecord[];
  total: number;
}
export const memoireProjetClient = {
  get: (projectId: string) => fetchJSON<MemoireProjetDTO>(`/memory/project/${encodeURIComponent(projectId)}`),
};
