import { fetchJSON } from "./base";

/** Une chose qui attend l'opérateur (`backend/mobile/attente.py`). */
export interface LigneAttenteDTO {
  id: string; cible: string;
  source: string; urgence: "maintenant" | "bientot" | "plus_tard";
  titre: string; detail: string; depuis: number | null;
  /** L'écran où la décision se prend. */
  vue: string; onglet: string;
  /** Elle peut se prendre dans la liste. */
  decision: boolean;
}
export interface AttenteDTO {
  lignes: LigneAttenteDTO[]; illisibles: string[]; partiel: boolean;
  /** Sans les lignes « plus tard ». */
  compte: number;
}

export const attenteClient = { lire: () => fetchJSON<AttenteDTO>("/mobile/attente") };
