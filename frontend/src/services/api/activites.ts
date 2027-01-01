import { API_BASE, fetchJSON } from "./base";

/** Ce qu'une fin a prouvé (`backend/preuves.py`) : les mêmes quatre mots partout. */
export type Preuve = "verifie" | "partiel" | "non_verifie" | "contredit";
export interface ActiviteDTO {
  id: string; cible: string; source: "atelier" | "mission" | "dialogue" | "studio" | "automatisme";
  titre: string; etat: "en_cours" | "fini" | "arrete"; preuve: Preuve | ""; detail: string;
  debut: number | null; fin: number | null; vue: string; onglet: string;
  /** Un dossier de preuves se télécharge. */
  dossier: boolean;
}
export interface ActivitesDTO { en_cours: ActiviteDTO[]; finies: ActiviteDTO[]; illisibles: string[] }

export const activitesClient = {
  lire: () => fetchJSON<ActivitesDTO>("/activites"),
  duProjet: (id: string) => fetchJSON<ActivitesDTO>(`/activites?projet=${encodeURIComponent(id)}`),
  /** Un lien ordinaire : le navigateur télécharge, l'interface n'a rien à garder en mémoire. */
  dossier: (a: Pick<ActiviteDTO, "source" | "cible">) => `${API_BASE}/activites/${a.source}/${encodeURIComponent(a.cible)}/dossier`,
};
