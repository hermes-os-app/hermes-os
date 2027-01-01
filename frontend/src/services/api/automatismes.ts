import { fetchJSON } from "./base";

export interface RegleDTO {
  id: string; quand: string; alors: string; texte: string; active: boolean; contient?: string; heure?: string; jours?: number[]; routine?: string;
  phrase: string; dernier: { le: number; sujet: string; fait: boolean; detail: string } | null;
}
export interface AutomatismesDTO {
  regles: RegleDTO[]; passages: { regle: string; le: number; sujet: string; fait: boolean; detail: string }[];
  quand: { id: string; phrase: string }[]; alors: { id: string; phrase: string; reglage: "" | "texte" | "routine" }[]; routines: { id: string; nom: string }[];
}
export type NouvelleRegle = Pick<RegleDTO, "quand" | "alors"> & Partial<Pick<RegleDTO, "texte" | "contient" | "heure" | "jours" | "routine">>;

const corps = (method: string, valeur: unknown) => ({ method, body: JSON.stringify(valeur) });
export const automatismesClient = {
  lire: () => fetchJSON<AutomatismesDTO>("/automatismes"),
  creer: (r: NouvelleRegle) => fetchJSON<AutomatismesDTO>("/automatismes", corps("POST", r)),
  essayer: (r: NouvelleRegle) => fetchJSON<{ fait: boolean; detail: string }>("/automatismes/essai", corps("POST", r)),
  basculer: (id: string, active: boolean) => fetchJSON<AutomatismesDTO>(`/automatismes/${id}`, corps("PATCH", { active })),
  retirer: (id: string) => fetchJSON<AutomatismesDTO>(`/automatismes/${id}`, { method: "DELETE" }),
};
