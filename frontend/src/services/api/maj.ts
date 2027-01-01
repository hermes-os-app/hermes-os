import { fetchJSON } from "./base";

// ── Mises à jour (2026-10-16) ────────────────────────────────────────

/** L'état d'un composant tel que `backend/maj/composants.py` le lit.
 *  `a_jour: null` : on ne sait pas — jamais présenté comme à jour. */
export interface EtatComposantMaj {
  id: "hermes_os" | "hermes_agent" | "llamacpp" | "strata" | "graphify" | "obsidian";
  nom: string;
  installee: string;
  disponible: string;
  a_jour: boolean | null;
  details: string[];
  bloque: string;
  erreur: string;
  verifie_le: number;
  /** Seulement annoncé : le système l'installe, pas Hermes OS. */
  annonce?: boolean;
}

export interface OperationMaj {
  id: string;
  debut: number;
  fini_le?: number;
  composants: string[];
  cibles?: Record<string, string>;
  statut: "en_cours" | "terminee" | "echouee";
  en_cours: string | null;
  journal: { t: number; message: string }[];
  resultats: Record<string, { ok: boolean; message: string; fini_le: number }>;
  redemarrage_requis?: boolean;
}

export interface VueMaj {
  verification: { le?: number; composants: Record<string, EtatComposantMaj> };
  operation: OperationMaj | null;
  historique: OperationMaj[];
  /** Pourquoi on ne peut pas mettre à jour maintenant (baux, campagnes, exécutions). */
  bloquants: string[];
  llamacpp_precedent: boolean;
  strata_precedent?: boolean;
  intervalle_s: number;
  /** Installation par le `.exe` seulement : la version suivie. Absent : une copie git. */
  canal?: "stable" | "essai" | null;
  /** Cette copie reçoit les versions signées par l'auteur : ni canal ni page GitHub. */
  source_signee?: boolean;
  /** Vrai sur le seul PC de l'auteur. */
  peut_publier?: boolean;
}

export interface VuePublication {
  derniere: { version: string; commit: string; publiee_le: number; taille: number } | null;
  prochaine: string;
  nouveautes: string[];
  /** Pourquoi rien ne peut partir maintenant ; vide sinon. */
  refus: string;
  suivi: { statut: "en_cours" | "reussi" | "echec"; message: string; journal: { t: number; message: string }[] } | null;
}

export const majClient = {
  etat: () => fetchJSON<VueMaj>("/maj"),
  verifier: () => fetchJSON<VueMaj>("/maj/verifier", { method: "POST" }),
  appliquer: (composants: string[]) =>
    fetchJSON<VueMaj>("/maj/appliquer", { method: "POST", body: JSON.stringify({ composants }) }),
  canal: (canal: "stable" | "essai") =>
    fetchJSON<VueMaj>("/maj/canal", { method: "POST", body: JSON.stringify({ canal }) }),
  publication: () => fetchJSON<VuePublication>("/maj/publication"),
  publier: () => fetchJSON<VuePublication>("/maj/publication", { method: "POST" }),
  revenirLlamacpp: () => fetchJSON<VueMaj & { message: string }>("/maj/llamacpp/revenir", { method: "POST" }),
  revenirStrata: () => fetchJSON<VueMaj & { message: string }>("/maj/strata/revenir", { method: "POST" }),
};
