import { fetchJSON } from "./base";

interface CasDTO { nom: string; raison: string }
export interface EssaisLentsDTO {
  resultat: {
    le: number; duree_s: number; reussis: number; echecs: CasDTO[]; sautes: CasDTO[];
    /** Pourquoi le passage n'a pas eu la carte graphique, ou vide. */
    carte: string;
    interrompu: string;
  } | null;
  programme: boolean;
}

export interface EssaiDeNuitDTO {
  en_cours: boolean;
  le: number | null;
  essais: { nom: string; etat: "ok" | "echec" | "passe"; dit: string; duree_s?: number }[];
}
export const essaiDeNuitClient = {
  lire: () => fetchJSON<EssaiDeNuitDTO>("/system/essai-de-nuit"),
  jouer: () => fetchJSON<EssaiDeNuitDTO>("/system/essai-de-nuit", { method: "POST" }),
};

export const essaisLentsClient = {
  lire: () => fetchJSON<EssaisLentsDTO>("/essais-lents"),
  programmer: (programme: boolean) => fetchJSON<EssaisLentsDTO>("/essais-lents/reglages", { method: "PUT", body: JSON.stringify({ programme }) }),
};
