import { fetchJSON } from "./base";

export type GesteStockage = "deplacer" | "jeter";
export interface ElementStockage {
  chemin: string; nom: string; genre: "modele" | "dossier"; octets: number; ailleurs: string; roles: string[]; traitements: string[];
  cite_par: string[]; etiquettes: string[]; utilise_le: number | null; utilise_source: "" | "executions" | "chat" | "rendus" | "acces";
  /** Pourquoi ce geste est impossible maintenant ; vide quand il est possible. */
  refus: Record<GesteStockage, string>;
}
export interface StockageDTO {
  releve_le: number | null; releve_en_cours: boolean; disque: { libre: number; total: number } | null;
  destinations: { point: string; libre: number; total: number }[]; elements: ElementStockage[];
  travail: { nom: string; geste: GesteStockage; depuis: number; octets: number; faits: number } | null;
  derniers: { nom: string; geste: GesteStockage; le: number; fait: boolean; detail: string }[];
}
export interface DemandeStockage { chemin: string; geste: GesteStockage; confirmation: string; point?: string }

export const stockageClient = {
  lire: () => fetchJSON<StockageDTO>("/stockage"),
  relever: () => fetchJSON<StockageDTO>("/stockage/releve", { method: "POST" }),
  demander: (d: DemandeStockage) => fetchJSON<{ statut: string; detail: string; vue: StockageDTO }>("/stockage/gestes", { method: "POST", body: JSON.stringify(d) }),
};
