import { fetchJSON } from "./base";

export interface ExplicationEcranDTO { reponse: string; modele: string; duree_s: number }

export const aideClient = {
  /** Une explication par le modèle local. 409 : la carte est tenue par un autre travail, rien n'est interrompu. */
  expliquer: (corps: { ecran: string; zone: string; texte: string; question: string; precedent: string }) =>
    fetchJSON<ExplicationEcranDTO>("/aide/expliquer", { method: "POST", body: JSON.stringify(corps) }),
};
