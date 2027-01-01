import { fetchJSON } from "./base";

export type GenreDuCatalogue = "modele" | "lora";
export type SourceDuCatalogue = "hub" | "civitai";
export interface FamilleDTO { id: string; nom: string; sert: string; licence: { nom: string; lien: string }; condition: string; pret: boolean | null; manque_octets: number; manque: string[] }
export interface TrouveDTO { source: SourceDuCatalogue; id: string; nom: string; auteur: string; telechargements: number; ferme: boolean; adresse: string; licence: string; commercial: boolean | null; mots: string[] }
export interface FichierDTO { nom: string; octets: number; version: string }
export interface RecuDTO { rel: string; famille: string; genre: GenreDuCatalogue; octets: number; le: number }
export interface ArriveeDTO { cle: string; nom: string; octets: number; recu: number; etat: "cours" | "fini" | "echec"; erreur: string | null }
export interface VueDTO { installe: boolean; familles: FamilleDTO[]; recus: RecuDTO[]; arrivees: ArriveeDTO[] }
type Reponse<T> = T & { success: boolean; error?: string; compte?: boolean };

/** Un refus du catalogue ; `compte` : la page de l'auteur veut une connexion, la personne télécharge elle-même. */
export class RefusDuCatalogue extends Error {
  constructor(message: string, readonly compte: boolean) { super(message); }
}
async function lire<T>(chemin: string, corps?: unknown): Promise<T> {
  const r = await fetchJSON<Reponse<T>>(chemin, corps ? { method: "POST", body: JSON.stringify(corps) } : undefined);
  if (!r.success) throw new RefusDuCatalogue(r.error || "le catalogue ne répond pas", r.compte === true);
  return r;
}
export const catalogueStudioClient = {
  vue: () => lire<VueDTO>("/studio/catalogue"),
  chercher: (famille: string, genre: GenreDuCatalogue, source: SourceDuCatalogue, q: string) =>
    lire<{ trouves: TrouveDTO[] }>(`/studio/catalogue/chercher?${new URLSearchParams({ famille, genre, source, q })}`),
  fichiers: (famille: string, genre: GenreDuCatalogue, source: SourceDuCatalogue, id: string) =>
    lire<{ fichiers: FichierDTO[] }>(`/studio/catalogue/fichiers?${new URLSearchParams({ famille, genre, source, id })}`),
  recevoir: (corps: { famille: string; genre?: GenreDuCatalogue; source?: SourceDuCatalogue; id?: string; nom?: string; accord: boolean; deja?: boolean }) => lire<VueDTO>("/studio/catalogue/recevoir", corps),
  retirer: (rel: string) => lire<VueDTO>("/studio/catalogue/retirer", { rel }),
};
