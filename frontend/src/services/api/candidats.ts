import { fetchJSON } from "./base";

export interface FichierCandidatDTO { nom: string; morceaux: string[]; octets: number; gio: number; quant: string; tient: boolean | null; place?: "carte" | "partage" | "trop" | null }
export interface ModeleDuCatalogueDTO {
  depot: string; telechargements: number; aimes: number; maj: string | null; ferme: boolean; architecture: string; parametres: number | null; fenetre: number | null;
  licence: { nom: string; libre: true | null }; outils: boolean; reflexion: boolean; images: boolean; gio: number | null; au_moins?: boolean; place: "carte" | "partage" | "trop" | null;
  connue: boolean | null; adresse: string; garde: string | null;
}
export interface CandidatDTO {
  id: string; sujet: string; extrait: string; le: number; etat: "garde" | "nuit" | "telechargement" | "essai" | "fini" | "echec";
  depots?: { depot: string; telechargements: number }[];
  fiche?: { depot: string; adresse: string; licence: { nom: string; libre: true | null }; ferme: boolean; architecture: string; connue: boolean | null; fenetre: number | null; fichiers: FichierCandidatDTO[]; conseille: string | null; source?: "hub" | "github" | "lien" | "disque"; images?: { nom: string; gio: number; octets: number } | null; outils?: boolean | null };
  employe?: string | null; modele?: string;
  choisi?: FichierCandidatDTO; recu?: number; erreur?: string | null; verdict?: string;
  mesure?: { charge_s: number; ecriture_tok_s: number; carte_gio: number | null; fenetre: number; images?: string | null; epreuves: { nom: string; reussi: boolean; coupee: boolean; duree_s: number; reponse: string }[] };
}
interface Liste { candidats: CandidatDTO[] }
const poster = (corps: unknown) => ({ method: "POST", body: JSON.stringify(corps) });
export const candidatsClient = {
  lire: () => fetchJSON<Liste>("/candidats"),
  garder: (c: { sujet: string; extrait?: string }) => fetchJSON<Liste>("/candidats", poster(c)),
  fiche: (c: { id: string; depot?: string }) => fetchJSON<Liste>(`/candidats/${c.id}/fiche`, poster({ depot: c.depot })),
  essayer: (c: { id: string; fichier: string; quand: "nuit" | "maintenant"; images?: boolean }) => fetchJSON<Liste>(`/candidats/${c.id}/essai`, poster({ fichier: c.fichier, quand: c.quand, images: c.images })),
  catalogue: (c: { q: string; tri: string; genre: string; nombre: number }) =>
    fetchJSON<{ modeles: ModeleDuCatalogueDTO[]; carte_gio: number }>(`/candidats/catalogue?${new URLSearchParams({ q: c.q, tri: c.tri, genre: c.genre, nombre: String(c.nombre) })}`),
  disque: () => fetchJSON<{ fichiers: { chemin: string; nom: string; gio: number }[] }>("/candidats/disque"),
  ouvrir: (c: { adresse?: string; chemin?: string }) => fetchJSON<Liste & { ouvert: string | null }>("/candidats/ouvrir", poster(c)),
  employer: (id: string) => fetchJSON<Liste>(`/candidats/${id}/emploi`, poster({})),
  cesser: (id: string) => fetchJSON<Liste>(`/candidats/${id}/emploi`, { method: "DELETE" }),
  annuler: (id: string) => fetchJSON<Liste>(`/candidats/${id}/essai`, { method: "DELETE" }),
  retirer: (id: string) => fetchJSON<Liste>(`/candidats/${id}`, { method: "DELETE" }),
};
