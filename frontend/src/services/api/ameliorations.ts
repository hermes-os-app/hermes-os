import { fetchJSON } from "./base";

/** Un changement de Hermes OS proposé par l'assistant (`backend/amelioration/`). */
export interface AmeliorationDTO {
  id: string; titre: string; etat: "chantier" | "essai" | "installation" | "installee" | "refusee" | "annulation" | "annulee" | "abandonnee";
  etape: string; raison: string; journal?: string; nombre?: number;
  fichiers: { chemin: string; etat: string }[]; patch: string; patch_tronque: boolean; refus: string[];
}
type Etat = Pick<AmeliorationDTO, "id" | "etat">;
const de = (id: string) => encodeURIComponent(id);

export const ameliorationsClient = {
  lister: () => fetchJSON<{ ameliorations: Omit<AmeliorationDTO, "fichiers" | "patch" | "patch_tronque" | "refus">[] }>("/ameliorations"),
  voir: (id: string) => fetchJSON<AmeliorationDTO>(`/ameliorations/${de(id)}`),
  installer: (id: string) => fetchJSON<Etat>(`/ameliorations/${de(id)}/installer`, { method: "POST" }),
  annuler: (id: string) => fetchJSON<Etat>(`/ameliorations/${de(id)}/annuler`, { method: "POST" }),
  abandonner: (id: string) => fetchJSON<Etat>(`/ameliorations/${de(id)}/abandonner`, { method: "POST" }),
};
