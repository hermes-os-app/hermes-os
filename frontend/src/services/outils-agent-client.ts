/**
 * Les commandes de Hermes Agent que Hermes OS expose sans les réimplémenter
 * (`backend/services/outils_agent.py`, 2026-10-23) : sauvegarde, audit de
 * sécurité (OSV.dev), arrêt d'urgence, approbations suggérées, recette d'un
 * projet. Chacune lance la commande de l'agent ; Hermes OS n'en tire aucune
 * décision à sa place.
 *
 * Chemins écrits en entier à chaque appel : le garde-fou d'orphelins
 * (test_pas_de_backend_orphelin) ne retrouve un appelant que dans un
 * littéral complet.
 */

import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface SortieCommande {
  ok: boolean;
  code?: number | null;
  duree_s?: number;
  raison?: string;
  sortie?: string;
  erreurs?: string;
  source?: string;
}

export interface FicheSauvegarde {
  ok: boolean; a: number; rapide: boolean; fichier: string | null; octets: number; code: number | null; erreurs: string;
}

export interface RecetteProjet extends SortieCommande {
  recette?: unknown;
}

async function appel<T>(chemin: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${chemin}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  if (!res.ok) throw await refusDe(res);
  return res.json();
}

export interface EchecOutil {
  outil: string; modele: string; appels: number; mal_ecrit: number; erreur: number; refuse: number; dernier: number | null; raison: string;
}
export interface EchecsOutils { jours: number; appels: number; rates: number; mal_ecrits?: number; refuses?: number; lignes: EchecOutil[]; absent?: boolean }

export interface Morceau { titre: string; jetons: number }
export interface PeseeDepart {
  total: number; a: number; modele: string;
  outils: { nom: string; jetons: number }[]; jetons_outils: number;
  consigne_agent: Morceau[]; jetons_consigne_agent: number;
  consigne_hermes_os: Morceau[]; jetons_consigne_hermes_os: number;
  competences: { nom: string; jetons: number; ouvertures: number | null }[]; jetons_competences: number;
}
export interface Depart { pesee: PeseeDepart | null; rangees: string[]; jours: number }

export const outilsAgentClient = {
  depart: () => appel<Depart>("/system/agent/depart"),
  rangerCompetences: (noms: string[], rangee: boolean) =>
    appel<{ rangees: string[] }>("/system/agent/depart/competences", { method: "POST", body: JSON.stringify({ noms, rangee }) }),
  echecsOutils: (jours: number) => appel<EchecsOutils>(`/system/agent/echecs-outils?jours=${jours}`),
  sauvegardeEtat: () => appel<{ derniere: FicheSauvegarde | null; due: boolean }>("/system/agent/sauvegarde"),
  sauvegarder: () => appel<FicheSauvegarde>("/system/agent/sauvegarde", { method: "POST" }),
  auditSecurite: () => appel<SortieCommande>("/system/agent/audit-securite", { method: "POST" }),
  arretUrgenceEtat: () => appel<{ engage: boolean; jalon: string | null; detail: string }>("/system/agent/arret-urgence"),
  arretUrgence: (engager: boolean, raison = "") =>
    appel<SortieCommande & { engage: boolean | null }>("/system/agent/arret-urgence", {
      method: "POST", body: JSON.stringify({ engager, raison }),
    }),
  approbationsSuggerees: () => appel<SortieCommande>("/system/agent/approbations-suggerees"),
  recetteProjet: (chemin: string) => appel<RecetteProjet>(`/system/agent/recette-projet?chemin=${encodeURIComponent(chemin)}`),
};
