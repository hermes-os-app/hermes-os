/**
 * Une exécution — Mission ou Objectif, même forme.
 *
 * Miroir exact de `backend/runs/projection.py` (`projeter`) et de
 * `backend/runs/journal_execution.py`. Aucune donnée ici n'est calculée
 * côté navigateur : la vue affiche ce que le backend a constaté, et dit
 * « non mesuré » quand il ne l'a pas.
 */

export type ModeExecution = "mission" | "objectif";

/** Un seul vocabulaire de phase pour les deux modes. `interrompue` :
 *  le backend connaît l'exécution comme active, mais aucune marche de son
 *  processus ne la porte (redémarrage) — elle ne doit jamais s'afficher
 *  comme « en cours ». */
export type PhaseExecution =
  | "preparation"
  | "planification"
  | "en_cours"
  | "attente_approbation"
  | "pause"
  | "interrompue"
  | "terminee"
  | "echouee"
  | "annulee"
  | string;

export type Qualite = "verifiee" | "partielle" | "contredite" | "non_mesuree";

export type GenreEntree =
  | "comprehension"
  | "plan"
  | "routage"
  | "bascule"
  | "outil"
  | "modification"
  | "test"
  | "aegis"
  | "attente"
  | "reprise"
  | "resultat"
  | "erreur"
  | "cycle";

export interface EntreeJournal {
  execution: string;
  seq: number;
  horodatage: string;
  genre: GenreEntree;
  niveau: "info" | "warning" | "error";
  type: string;
  titre: string;
  /** `preuve` : rattachée par l'événement ou le fil qui l'a produite.
   *  `projet` : rattachée parce qu'une seule exécution tournait sur ce
   *  projet — plus faible, et dit comme tel. */
  attribution: "preuve" | "projet";
  donnees: Record<string, unknown>;
  mission_id: string;
  goal_id: string;
  run_id: string;
  task_id: string;
  node_id: string;
  attempt: number;
}

export interface ProjetExecution {
  id: string;
  nom: string;
  racine: string;
  depot: string;
  branche: string;
  validation: string;
  actif: boolean | null;
}

export interface RoutageTache {
  modele?: string;
  modele_demande?: string;
  runtime_servi?: string;
  runtime_demande?: string;
  fournisseur?: string;
  raison?: string;
  arbitrage?: Record<string, unknown>;
  duree_ms?: number;
  jetons_entree?: number;
  jetons_sortie?: number;
  jetons_mesures?: boolean;
  debit_tok_s?: number | null;
  appels_outils?: number;
}

export interface RunExecution {
  identifiant: string;
  mission: string;
  parent: string | null;
  tentative: number;
  objectif: string;
  agent: string;
  modele: string;
  runtime: string;
  fournisseur: string;
  statut: string;
  cause: string | null;
  raison: string;
  remede: string;
  jetons_entree: number;
  jetons_sortie: number;
  decision: Record<string, string> | null;
  vram_reservee_octets: number | null;
  vram_machine_pic_octets: number | null;
  cree_le: string;
  demarre_le: string | null;
  fini_le: string | null;
}

export interface TacheExecution {
  id: string;
  titre: string;
  description: string;
  statut: "pending" | "ready" | "running" | "completed" | "failed" | "blocked" | "skipped";
  depend_de: string[];
  vague: number | null;
  /** Recommandation du planificateur, **avant** exécution. Vide dès que la
   *  tâche a tourné : ce n'est jamais le modèle servi. */
  recommande: string;
  modele_servi: string;
  modele_demande: string;
  runtime_servi: string;
  duree_ms: number;
  tentatives: number;
  outils_appeles: number;
  modifications: number;
  resultat: string;
  erreurs: { titre: string; cause: string; remede: string; indice: string }[];
  routage: RoutageTache | null;
  run: RunExecution | null;
  competences: string[];
  type: string;
}

export interface Approbation {
  id: string;
  action_type: string;
  description: string;
  target_path: string | null;
  requesting_agent: string;
  reason: string;
  status: "pending" | "approved" | "refused" | "used";
  task_id: string | null;
  created_at: string;
  decided_at: string | null;
  expires_at: string | null;
  expired: boolean;
  portee: string;
}

export interface Recuperation {
  tache: string;
  titre: string;
  cause: string;
  indice: string;
  remede: string;
  raison: string;
}

export interface ProjectionExecution {
  id: string;
  mode: ModeExecution;
  mission_id: string;
  goal_id: string;
  titre: string;
  demande: string;
  interpretation: {
    texte: string;
    domaine: string;
    langue: string;
    complexite: number;
    contraintes: Record<string, unknown>;
    memoire: string;
  } | null;
  statut: string;
  phase: PhaseExecution;
  vivant: boolean;
  raison: string;
  cree_le: string | null;
  demarre_le: string | null;
  fini_le: string | null;
  projet: ProjetExecution | null;
  plan: {
    taches: TacheExecution[];
    vagues: string[][];
    decomposition: string;
    generique: boolean;
    tentatives_mission: number;
  } | null;
  progression: {
    total: number;
    terminees: number;
    echouees: number;
    en_cours: number;
    en_attente: number;
    bloquees: number;
    pct: number;
  };
  tache_courante: string | null;
  runs: RunExecution[];
  approbations: Approbation[];
  approbation_en_attente: Approbation | null;
  porte_previsionnelle: { verdict: string; raison: string } | null;
  verification: Record<string, unknown> | null;
  qualite: Qualite;
  fichiers: { crees: string[]; modifies: string[]; supprimes: string[] } | null;
  checkpoint: string | null;
  budget: { budget_s: number; consomme_s: number | null } | null;
  recuperation: Recuperation[];
  resultat: {
    resume: string | null;
    sorties: { task: string; chars: number; content: string }[];
    erreurs: string[];
    duree_ms: number | null;
    lecons: string[];
    ameliorations: string[];
  } | null;
  journal: { dernier_seq: number; entrees: number };
  actions: { demarrer: boolean; pause: boolean; reprendre: boolean; annuler: boolean };
  /** Présents seulement en réponse à une action. */
  refus?: string;
  suite?: Record<string, unknown>;
  avertissement?: string;
}

export interface ResumeExecution {
  id: string;
  mode: ModeExecution;
  titre: string;
  statut: string;
  phase: PhaseExecution;
  vivant: boolean;
  cree_le: string | null;
  /** Absents d'un backend antérieur au 2026-10-16 : le ciel du jour
   *  retombe alors sur « non mesuré », jamais sur « vérifié ». */
  fini_le?: string | null;
  qualite?: string;
  progression: number;
  taches: number;
  projet: string;
}

export interface PolitiqueExecution {
  /** Stratégie de routage local/cloud en vigueur (`ral/routage_hybride`). */
  strategie_routage?: string;
  repli_local?: boolean;
  routage: "auto" | "impose";
  modele_impose: string;
  cloud_disponible: boolean;
  local_strict: boolean;
  harnais_agent: boolean;
  budget_tour_agent_s: number;
  budget_mission_defaut_s: number;
  niveau_autonomie: string | null;
  parallelisme: string;
}

export interface DiffFichier {
  chemin: string;
  disponible: boolean;
  raison?: string;
  etat?: "cree" | "modifie" | "supprime";
  diff?: string;
  tronque?: boolean;
}
