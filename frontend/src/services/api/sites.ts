import { fetchJSON } from "./base";

export type PorteeSite = "appareils" | "internet";
export interface SiteDTO { site: string; portee: PorteeSite; adresse: string; servie: string | null; versions: string[]; le: number }
export interface ExamenSite { possible: boolean; raison?: string; fichiers?: number; octets?: number; bloquants?: string[]; alertes?: string[] }
interface Liste { sites: SiteDTO[] }
export const sitesClient = {
  lire: () => fetchJSON<Liste>("/sites"),
  examiner: (travail: string) => fetchJSON<ExamenSite>(`/sites/examen/${travail}`),
  publier: (c: { travail: string; nom: string; portee: PorteeSite }) =>
    fetchJSON<Partial<Liste> & { statut: "accord" | "refuse" | "en_ligne"; adresse?: string; raison?: string }>("/sites", { method: "POST", body: JSON.stringify(c) }),
  revenir: (id: string, version: string) => fetchJSON<Liste>(`/sites/${id}/version`, { method: "POST", body: JSON.stringify({ version }) }),
  retirer: (id: string) => fetchJSON<Liste>(`/sites/${id}`, { method: "DELETE" }),
};
