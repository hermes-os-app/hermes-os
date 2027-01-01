import { fetchJSON } from "./base";

export interface RegleAvantDTO { id: string; avant: string; alors: string; contient: string; texte: string; active: boolean; phrase: string; passages: number; dernier: number | null }
export interface ReglesAvantDTO { regles: RegleAvantDTO[]; avant: { id: string; phrase: string }[]; alors: { id: string; phrase: string }[] }
export type NouvelleRegleAvant = Pick<RegleAvantDTO, "avant" | "alors" | "contient" | "texte">;

export const reglesAvantClient = {
  lire: () => fetchJSON<ReglesAvantDTO>("/security/avant"),
  ajouter: (r: NouvelleRegleAvant) => fetchJSON<ReglesAvantDTO>("/security/avant/regles", { method: "POST", body: JSON.stringify(r) }),
  basculer: (id: string, active: boolean) => fetchJSON<ReglesAvantDTO>(`/security/avant/regles/${id}`, { method: "PATCH", body: JSON.stringify({ active }) }),
  retirer: (id: string) => fetchJSON<ReglesAvantDTO>(`/security/avant/regles/${id}`, { method: "DELETE" }),
};
