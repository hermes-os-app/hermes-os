import { fetchJSON } from "./base";

/** Un passage trouvé dans un contenu (`backend/recherche/partout.py`). */
export interface PassageDTO {
  id: string; famille: "note" | "message" | "travail" | "souvenir";
  titre: string; extrait: string;
  vue: string; param: string | null;
  /** Le fichier de la note, sur cette machine. */
  lien: string | null;
}
export interface RechercheDTO { resultats: PassageDTO[]; illisibles: string[] }

export const rechercheClient = {
  chercher: (q: string) => fetchJSON<RechercheDTO>(`/recherche?q=${encodeURIComponent(q)}`),
};
