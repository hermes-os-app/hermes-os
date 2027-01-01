/**
 * `GET /api/v1/cockpit/overview` — miroir exact de `backend/runs/situation.py`.
 *
 * Une projection de `runs/projection.py` : aucun champ ici n'est calculé
 * côté navigateur, et un champ `null` veut dire « le backend ne l'a pas
 * enregistré », jamais zéro.
 */

import type { Approbation, PhaseExecution, Qualite, ModeExecution, Recuperation } from "@/types/execution";

export interface RoutageEnregistre {
  execution: string;
  tache: string;
  horodatage: string | null;
  modele: string;
  modele_demande: string;
  runtime_servi: string;
  runtime_demande: string;
  fournisseur: string;
  raison: string;
  arbitrage: Record<string, string> | null;
  contexte_requis: number | null;
  contexte_servi: number | null;
}

export interface VerificationResumee {
  verdict: "reussi" | "echoue" | "indisponible" | null;
  measured: boolean | null;
  verified: boolean | null;
  contradicted: boolean | null;
  mesure_impossible: boolean | null;
  summary: string | null;
  tests: { ran: boolean | null; passed: boolean | null; reason: string | null } | null;
  /** `null` : aucun manifeste déclaré — pas « zéro manquant ». */
  manquants: number | null;
  defauts: string[];
  tests_echouent: boolean;
}

export interface TacheSituation {
  id: string;
  titre: string;
  statut: string;
  /** `false` : la tâche où l'exécution s'est arrêtée, pas une tâche qui tourne. */
  en_cours: boolean;
  modele: string;
  runtime: string;
  agent: string;
  tentatives: number;
  erreurs: number;
}

export interface ExecutionSituation {
  id: string;
  mode: ModeExecution;
  mission_id: string;
  goal_id: string;
  titre: string;
  statut: string;
  phase: PhaseExecution;
  vivant: boolean;
  raison: string;
  cree_le: string | null;
  demarre_le: string | null;
  fini_le: string | null;
  projet: { id: string; nom: string; racine: string; validation: string } | null;
  progression: {
    total: number; terminees: number; echouees: number; en_cours: number;
    en_attente: number; bloquees: number; pct: number;
  };
  tache: TacheSituation | null;
  approbation_en_attente: Approbation | null;
  approbations: string[];
  porte_previsionnelle: { verdict: string; raison: string } | null;
  qualite: Qualite;
  verification: VerificationResumee | null;
  budget: { budget_s: number; consomme_s: number | null } | null;
  recuperation: Recuperation[];
  erreurs: number;
  routage: RoutageEnregistre | null;
}

export interface SeuilsRessources {
  vram?: { alerte_pct: number; critique_pct: number };
  ram?: { alerte_pct: number; critique_pct: number };
  temperature_alerte_c?: number;
}

export interface SituationCockpit {
  genere_le: string;
  travail: {
    actives: ExecutionSituation[];
    interrompues: ExecutionSituation[];
    preparation: ExecutionSituation[];
    recentes: ExecutionSituation[];
  };
  compte: { executions: number; actives: number; interrompues: number; preparation: number };
  approbations_liees: Record<string, string>;
  dernier_routage_mission: RoutageEnregistre | null;
  /** `null` : le ResourceManager n'est pas monté — aucune règle de pression. */
  seuils: SeuilsRessources | null;
}

/** La trame `system.metrics` du canal `/ws` (`backend/api/routes/ws.py`),
 *  toutes les 2 s tant qu'un client écoute. Seule source de la charge CPU
 *  et de la charge GPU : `/runtime/resources` rend `utilization_pct: null`. */
export interface MesureSysteme {
  gpu?: { vram_used_gb?: number; vram_total_gb?: number; vram_used_pct?: number; temp_c?: number | null; load_pct?: number | null };
  loaded_models?: { name: string; context_length?: number | null }[];
  cpu_load_pct?: number | null;
  ram_used_gb?: number;
  ram_total_gb?: number;
  swap_used_gb?: number;
  swap_total_gb?: number;
  /** Heure de réception, posée par le Cockpit (la trame a son `timestamp`). */
  recu_le?: string;
}
