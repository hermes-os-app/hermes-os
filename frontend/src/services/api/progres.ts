import { fetchJSON } from "./base";

export interface EchecDTO {
  id: string; titre: string; nature: "defaut" | "ressource" | "coupure"; lieux: string[]; fois: number; derniere: number; exemple: string;
  etat: "ouverte" | "revenue" | "en_correction" | "corrige" | "ignoree";
}
export interface AutomatisationDTO {
  id: string; genre: "regle" | "routine" | "competence"; titre: string; consigne: string; heure: string; jours: number[]; quand?: string; fois: number;
  etat: "proposee" | "accord" | "acceptee" | "plus_tard" | "jamais" | "arretee"; essai?: { quand: number; demandee: boolean }[];
  passages?: number; gagne_s?: number; inutile?: boolean;
}
export interface ChangementDTO {
  id: string; le: number; domaine: string; quoi: string; statut: "pose" | "pret" | "fait" | "ecarte"; detail: string; defaire: object | null; annule: boolean;
}
export interface AutonomieDTO {
  domaines: { id: string; nom: string; actif: boolean }[]; pause: boolean; le: number | null; journal: ChangementDTO[]; statut?: "fait" | "approbation_requise";
}
export interface ProgresDTO {
  echecs: EchecDTO[]; pannes: { id: string; titre: string; detail: string; depuis: number | null }[]; automatisations: AutomatisationDTO[];
  autonomie: AutonomieDTO; consignes: { id: string; texte: string }[];
  correction: { id: string; titre: string; etat: string; prouvee: boolean | null } | null;
}

export const progresClient = {
  lire: () => fetchJSON<ProgresDTO>("/progres"),
  ranger: (id: string, etat: string) => fetchJSON(`/progres/echecs/${id}`, { method: "POST", body: JSON.stringify({ etat }) }),
  corriger: (id: string) => fetchJSON(`/progres/echecs/${id}/corriger`, { method: "POST", body: "{}" }),
  repondre: (id: string, reponse: string) => fetchJSON<AutomatisationDTO>(`/progres/automatisations/${id}`, { method: "POST", body: JSON.stringify({ reponse }) }),
  modifier: (id: string, corps: { consigne: string; heure: string; jours: number[] }) => fetchJSON(`/progres/automatisations/${id}`, { method: "PATCH", body: JSON.stringify(corps) }),
  domaine: (id: string, actif: boolean) => fetchJSON<AutonomieDTO>(`/progres/domaines/${id}`, { method: "POST", body: JSON.stringify({ actif }) }),
  reprendre: () => fetchJSON("/progres/reprendre", { method: "POST", body: "{}" }),
  annuler: (id: string) => fetchJSON(`/progres/journal/${id}/annuler`, { method: "POST", body: "{}" }),
  oublier: (id: string) => fetchJSON(`/assistant/corrections/${id}`, { method: "DELETE" }),
};
