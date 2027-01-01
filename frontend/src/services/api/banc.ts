import { fetchJSON } from "./base";

// ── Le banc de l'Arsenal : niveaux par compétence, duels, cas réels. Miroir de backend/benchmark_suite/echelle/routes.py. ──

export interface BancCompetenceDTO {
  note: number | null; erreur: number | null; essais: number;
  niveaux: Record<string, [number, number]>; coupees: number; duree_s: number;
}
export interface BancFicheDTO {
  modele: string; note?: number | null; erreur?: number | null; competences?: Record<string, BancCompetenceDTO>;
  vitesse?: number | null; duree_moyenne_s?: number | null; le?: number | null; a_remesurer?: boolean; cas?: [number, number];
  /** Versions du moteur qui ont donné ces notes, et celle qui sert aujourd'hui. Une différence prévient, elle n'efface rien. */
  versions?: string[]; version_servie?: string; autre_version?: boolean;
  fenetre?: number; vram_gb?: number | null; vision?: boolean;
}
/** Le seul conseil de l'Arsenal. "a_mesurer" : le modèle en place n'a pas toutes ses notes, il n'est donc battu par personne. */
export interface BancConseilDTO { etat: "mieux" | "bien" | "a_mesurer" | "service"; modele: string | null; provisoire?: boolean; outils_jamais_essayes?: boolean }
export interface BancRoleDTO { role: string; competences: string[]; titulaire: BancFicheDTO; candidats: BancFicheDTO[]; conseil?: BancConseilDTO }
export interface BancDuelDTO { epreuves: number; reussies: [number, number]; seul: [number, number]; preuve: number; gagnant: 0 | 1 | null }
export interface BancPasseDTO {
  id: string; genre: "tri" | "role" | "duel" | "profil"; role: string; modeles: string[];
  options: { nuit?: boolean; serie?: number; rapide?: boolean; des?: number; jusqu_a?: number };
  statut: "en_attente" | "en_cours" | "terminee" | "arretee" | "echouee"; message: string;
  resultat: { duel?: BancDuelDTO; fiches?: BancFicheDTO[]; tri?: Record<string, { reussies: number; jouees: number; total: number }> };
  cree_le: number; commence_le: number | null; fini_le: number | null;
}
export interface BancCasDTO { id: string; question: string; attendus: string[]; interdits: string[]; source: string; le: number }
export interface BancReponseDTO {
  reglage: string; epreuve: string; modele: string; competence: string; niveau: number; graine: number; reussi: boolean;
  fin: string; raison: string; jetons: number; vitesse: number | null; tours: number; duree_s: number; le: number;
}
export interface BancVueDTO {
  roles: BancRoleDTO[]; competences: Record<string, string>; modeles: string[]; passes: BancPasseDTO[]; cas: BancCasDTO[];
  active: { id: string; genre: string; role: string; modeles: string[]; modele: string; epreuve: string; faites: number; gardees: number; debut: number } | null;
  nuit: [number, number]; profils?: BancProfilDTO[];
  /** Essai avec les vrais outils de l'agent : `null`, jamais fait. */
  agent?: Record<string, boolean | null>;
  /** Ce qu'une nuit aurait encore à mesurer, par modèle. */
  reste?: Record<string, string[]>;
}
export interface BancProfilDTO { modele: string; competences: Record<string, BancCompetenceDTO>; moyenne: number; vitesse: number | null; duree_moyenne_s: number | null; a_remesurer: boolean; versions?: string[]; version_servie?: string; autre_version?: boolean }
export interface BancDemandeDTO { genre: "tri" | "role" | "duel"; role?: string; modeles: string[]; nuit?: boolean }

const poster = <T,>(chemin: string, corps: unknown) => fetchJSON<T>(chemin, { method: "POST", body: JSON.stringify(corps) });

export const bancClient = {
  vue: () => fetchJSON<BancVueDTO>("/banc"),
  demander: (d: BancDemandeDTO) => poster<{ id: string }>("/banc/mesures", d),
  nuit: (modeles: string[]) => poster<{ ids: string[] }>("/banc/nuit", { modeles }),
  mesure: (id: string) => fetchJSON<BancPasseDTO>(`/banc/mesures/${encodeURIComponent(id)}`),
  arreter: (id: string) => poster<{ arrete: boolean }>(`/banc/mesures/${encodeURIComponent(id)}/arreter`, {}),
  reponses: (modele: string, competence: string) => fetchJSON<{ reponses: BancReponseDTO[] }>(
    `/banc/reponses?modele=${encodeURIComponent(modele)}&competence=${encodeURIComponent(competence)}`),
  reponse: (reglage: string, epreuve: string) => fetchJSON<BancReponseDTO & { texte: string; enonce: string; image: string | null }>(
    `/banc/reponses/${encodeURIComponent(reglage)}/${encodeURIComponent(epreuve)}`),
  ajouterCas: (c: { question: string; attendus: string[]; interdits: string[]; source?: string }) => poster<{ id: string }>("/banc/cas", c),
  retirerCas: (id: string) => fetchJSON<{ retire: boolean }>(`/banc/cas/${encodeURIComponent(id)}`, { method: "DELETE" }),
  appliquer: (role: string, modele: string) => poster<{ etat: string }>("/banc/appliquer", { role, modele }),
};
