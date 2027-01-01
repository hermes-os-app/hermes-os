import type { DiffFichier, EntreeJournal as EntreeJournalExecution, ModeExecution, PolitiqueExecution, ProjectionExecution, ResumeExecution } from "@/types/execution";
import type { SituationCockpit } from "@/types/cockpit";
import { fetchJSON } from "./base";

// ── Exécutions (2026-10-07) ──────────────────────────────────────────
// Mission et Objectif, deux modes d'un même moteur : une adresse par
// exécution, une forme de réponse (`backend/runs/projection.py`). Rien ici
// n'est recomposé côté navigateur.


export interface NouvelleExecutionDTO {
  mode: ModeExecution;
  texte: string;
  titre?: string;
  projet_id?: string;
  modele_id?: string;
  budget_s?: number;
  demarrer?: boolean;
  /** Déposées dans le workspace du projet et décrites par Hermes Eyes
   *  avant le départ (`backend/runs/pieces_jointes.py`). */
  images?: { nom: string; donnees_b64: string }[];
  /** Routage de cette exécution ; vide = la politique de l'opérateur
   *  (`backend/ral/routage_hybride.py`). */
  routage?: { strategie: string; modele: string };
}

export type StrategieRoutage = "local_uniquement" | "local_d_abord" | "hybride" | "cloud_d_abord";

/** `GET /executions/routage` — la politique en vigueur et ce que le cloud
 *  peut servir maintenant. */
export interface PolitiqueRoutage {
  strategie: StrategieRoutage;
  repli_local: boolean;
  types_cloud: string[];
  complexite_min: number;
  contexte_min: number;
  modele_cloud: string;
}

export interface EtatRoutage {
  politique: PolitiqueRoutage;
  defauts: PolitiqueRoutage;
  strategies: StrategieRoutage[];
  types_tache: string[];
  cloud: { ouvert: boolean; raison: string; modeles: { id: string; nom: string; contexte: number }[] };
}

/** `POST /executions/preparer` — une proposition, jamais appliquée d'office. */
export interface PreparationDemande {
  mode: ModeExecution;
  texte: string;
  sections: Record<string, string[]>;
  manques: string[];
  deja_structuree: boolean;
}

export type ActionExecution = "demarrer" | "pause" | "reprendre" | "annuler";

export const enc = encodeURIComponent;

/** `backend/runs/publication.py` : une copie filtrée du site derrière un
 *  tunnel Cloudflare éphémère. */
export interface EtatPublication {
  publiee: boolean;
  url: string;
  fichiers?: number;
}

export const executionsClient = {
  list: (limite = 100) =>
    fetchJSON<{ executions: ResumeExecution[]; total: number }>(`/executions?limite=${limite}`)
      .then((d) => d.executions ?? []),
  get: (id: string) => fetchJSON<ProjectionExecution>(`/executions/${enc(id)}`),
  journal: (id: string, apres = 0) =>
    fetchJSON<{ execution: string; entrees: EntreeJournalExecution[]; dernier_seq: number }>(
      `/executions/${enc(id)}/journal?apres=${apres}`,
    ),
  create: (data: NouvelleExecutionDTO) =>
    fetchJSON<ProjectionExecution>("/executions", { method: "POST", body: JSON.stringify(data) }),
  // Une route écrite par action, pas `/${action}` : les tests qui
  // confrontent le Cockpit aux routes servies lisent ces chemins
  // littéralement, et un segment calculé leur serait invisible.
  action: (id: string, action: ActionExecution) => {
    const chemins: Record<ActionExecution, string> = {
      demarrer: `/executions/${enc(id)}/demarrer`,
      pause: `/executions/${enc(id)}/pause`,
      reprendre: `/executions/${enc(id)}/reprendre`,
      annuler: `/executions/${enc(id)}/annuler`,
    };
    return fetchJSON<ProjectionExecution>(chemins[action], { method: "POST" });
  },
  decider: (id: string, approbationId: string, approuve: boolean) =>
    fetchJSON<ProjectionExecution>(`/executions/${enc(id)}/approbations/${enc(approbationId)}`, {
      method: "POST",
      body: JSON.stringify({ approuve }),
    }),
  politique: () => fetchJSON<PolitiqueExecution>("/executions/politique"),
  routage: () => fetchJSON<EtatRoutage>("/executions/routage"),
  reglerRoutage: (p: PolitiqueRoutage) =>
    fetchJSON<{ politique: PolitiqueRoutage }>("/executions/routage", { method: "PUT", body: JSON.stringify(p) }),
  reinitialiserRoutage: () =>
    fetchJSON<{ politique: PolitiqueRoutage }>("/executions/routage", { method: "DELETE" }),
  preparer: (d: { mode: ModeExecution; texte: string; projet_id?: string }) =>
    fetchJSON<PreparationDemande>("/executions/preparer", { method: "POST", body: JSON.stringify(d) }),
  /** Retire une exécution que plus rien ne fait avancer (terminée,
   *  échouée, annulée, bloquée). Le workspace et l'audit restent. */
  supprimer: (id: string) =>
    fetchJSON<{ supprimee: string; mode: string }>(`/executions/${enc(id)}`, { method: "DELETE" }),
  purger: (mode?: "mission" | "objectif") =>
    fetchJSON<{ supprimees: string[]; total: number }>(
      `/executions/purger${mode ? `?mode=${enc(mode)}` : ""}`, { method: "POST" }),
  publication: (id: string) => fetchJSON<EtatPublication>(`/executions/${enc(id)}/publication`),
  publier: (id: string) =>
    fetchJSON<EtatPublication>(`/executions/${enc(id)}/publication`, { method: "POST" }),
  depublier: (id: string) =>
    fetchJSON<EtatPublication>(`/executions/${enc(id)}/publication`, { method: "DELETE" }),
  diff: (id: string, chemin: string) =>
    fetchJSON<DiffFichier>(`/executions/${enc(id)}/diff?chemin=${enc(chemin)}`),
};

/** La situation du Cockpit (2026-10-08) — `backend/runs/situation.py`.
 *  Lecture seule : les actions restent sur `/executions` et
 *  `/security/approvals`, derrière leurs portes. */
export const cockpitClient = {
  overview: () => fetchJSON<SituationCockpit>("/cockpit/overview"),
};
