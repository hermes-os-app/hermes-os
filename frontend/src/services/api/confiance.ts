import { fetchJSON } from "./base";

export interface LigneHistorique { id: string; le: number; quoi: string; source: "chat" | "carnet" | "fichier"; annulable: boolean; annulee: boolean; raison: string }
export type ChoixAction = "toujours" | "demander" | "jamais";
export interface ChoixDesActions { actions: { action: string; nom: string; choix: ChoixAction; grave: boolean }[]; dossiers: string[] }

export const confianceClient = {
  historique: () => fetchJSON<{ lignes: LigneHistorique[] }>("/historique"),
  annuler: (id: string) => fetchJSON<{ lignes: LigneHistorique[] }>(`/historique/${encodeURIComponent(id)}/annuler`, { method: "POST" }),
  choix: () => fetchJSON<ChoixDesActions>("/security/choix"),
  choisir: (action: string, choix: ChoixAction) => fetchJSON<ChoixDesActions>("/security/choix", { method: "PUT", body: JSON.stringify({ action, choix }) }),
  interdire: (chemin: string) => fetchJSON<ChoixDesActions>("/security/dossiers-interdits", { method: "POST", body: JSON.stringify({ chemin }) }),
  permettre: (chemin: string) => fetchJSON<ChoixDesActions>(`/security/dossiers-interdits?chemin=${encodeURIComponent(chemin)}`, { method: "DELETE" }),
};
