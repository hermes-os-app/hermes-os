import { API_BASE, fetchJSON } from "./base";

export interface CopieDTO { le: number; octets: number; duree_s: number; fichier: string; bases: number; lignes: number; fichiers: number; ratees: string[] }
interface EchecDTO { le: number; raison: string }
export interface SauvegardesDTO {
  reglages: { disque: string; disque_chiffre: string; dossiers: string[] };
  disques: { point: string; libre: number; total: number }[];
  resultats: {
    copie?: CopieDTO; chiffree?: CopieDTO; echec_copie?: EchecDTO | null; echec_chiffree?: EchecDTO | null;
    essai?: { le: number; fait: boolean; detail: string; bases?: number; lignes?: number };
  };
  estimation: { octets: number; bases: number; ecartes: { chemin: string; octets: number; raison: string }[] };
  /** L'endroit de la clé, jamais la clé. */
  cle: string;
  programmee: boolean;
}

/** « Changer de PC » : tout dans un fichier protégé par une phrase. */
export interface ValiseDTO {
  travail: { etat: "repos" | "en_cours" | "fait" | "echec"; quoi?: "faire" | "ouvrir"; fichier?: string; octets?: number; fichiers?: number; erreur?: string };
  attente: { le: number; fichiers: number; conversations: number; ici: number; source: string } | null;
  derniere: { fait: boolean; le: number; detail?: string; conversations?: number; ecart?: string } | null;
  trouvees: { chemin: string; nom: string; octets: number; le: number }[];
  sortie: string;
}

export const sauvegardesClient = {
  lire: () => fetchJSON<SauvegardesDTO>("/sauvegardes"),
  regler: (r: SauvegardesDTO["reglages"]) => fetchJSON<SauvegardesDTO>("/sauvegardes/reglages", { method: "PUT", body: JSON.stringify(r) }),
  /** Un lien ordinaire : des années de conversations ne passent pas par la mémoire de la page. */
  urlExport: `${API_BASE}/sauvegardes/export`,
  valise: () => fetchJSON<ValiseDTO>("/sauvegardes/valise"),
  /** Sans `fichier`, en faire une ; avec, l'ouvrir et la vérifier. Rien n'est remplacé avant le prochain démarrage. */
  faireLaValise: (corps: { phrase: string; fichier?: string }) =>
    fetchJSON<ValiseDTO>("/sauvegardes/valise", { method: "POST", body: JSON.stringify(corps) }),
  annulerLaReprise: () => fetchJSON<ValiseDTO>("/sauvegardes/valise", { method: "DELETE" }),
};
