import { fetchJSON } from "./base";

/** Un jour civil ; `null` quand la source n'a pas pu se lire, jamais zéro. */
export interface JourBilanDTO { jour: string; conversations: number | null; rendus: number | null; travaux: number | null }
export interface BilanSemaineDTO {
  /** Absent d'un serveur d'avant le 2026-12-28. */
  jours?: JourBilanDTO[];
  du: number; au: number; faits: string[]; echecs: string[]; ecrans_non_ouverts: string[]; illisibles: string[];
  proposition: { texte: string; vue: string } | null;
}
export interface AuditEcransDTO {
  dernier: { le: number; pires: { ecran: string; taille: string; quoi: string }[]; ecrans: { ecran: string; taille: string; charge_s: number | null; defauts: string[] }[] } | null;
  travail: { etat: "repos" | "en_cours" | "echec"; depuis?: number; erreur?: string };
}

export const bilanClient = {
  semaine: () => fetchJSON<BilanSemaineDTO>("/bilan/semaine"),
  /** Le jour d'ouverture d'un écran, rien d'autre : il sert à dire lesquels ne servent pas. */
  ecranOuvert: (ecran: string) => fetchJSON<{ success: boolean }>("/bilan/ecran", { method: "POST", body: JSON.stringify({ ecran }) }),
};
export const ecransClient = {
  audit: () => fetchJSON<AuditEcransDTO>("/ecrans/audit"),
  lancer: () => fetchJSON<AuditEcransDTO>("/ecrans/audit", { method: "POST" }),
};
