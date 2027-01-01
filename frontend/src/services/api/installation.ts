import { fetchJSON } from "./base";

// ── Installation (2026-12-25) : `backend/installation/service.py` ────

export type EtatElement = "pret" | "a_essayer" | "absent" | "echec" | "attente" | "en_file" | "en_cours" | "impossible";

export interface ElementInstallation {
  id: string;
  nom: string;
  sert_a: string;
  groupe: "modele" | "outil" | "guide";
  etat: EtatElement;
  detail: string;
  essaye_le?: number | null;
  octets: number;
  licence: string;
  lien: string;
  memoire: string;
  /** Ce qu'il faut confirmer en plus de la licence, mot pour mot. */
  condition: string;
  page: [string, string] | null;
  installable: boolean;
  essayable: boolean;
  retirable: boolean;
  /** Déjà sur le disque, même si son essai attend autre chose. */
  present?: boolean;
}

export interface PropositionModeles {
  /** Deux lettres, ou vide quand rien ne le dit. */
  pays: string;
  /** Lu sur la machine, pas encore confirmé par l'utilisateur. */
  pays_devine: boolean;
  usage: "personnel" | "professionnel";
  libre: number | null;
  lignes: { id: string; verdict: "conseille" | "possible" | "a_confirmer" | "ecarte"; raison: string }[];
}

export interface VueInstallation {
  /** Installé par le `.exe`. Faux sur une copie git. */
  paquet: boolean;
  /** Première ouverture, par le `.exe` ou un dépôt cloné : l'accueil guide la suite. */
  accueil: boolean;
  identite: { prenom: string; ville: string };
  elements: ElementInstallation[];
  file: string[];
  courant: { id: string; nom: string; etape: "installation" | "essai"; debut: number; fait: number | null; total: number | null;
    debit: number; reste_s: number | null; journal: string[] } | null;
  lot: string;
  accueil_vu: boolean;
  /** Une vraie question et une vraie petite mission ont réussi. */
  pret: boolean;
  /** Absente quand le conseil n'a pas pu se calculer : la page reste utilisable. */
  proposition: PropositionModeles | null;
  lots: Record<"base" | "essentiel" | "complet" | "studio", { octets: number; elements: string[] }>;
}

export const installationClient = {
  etat: () => fetchJSON<VueInstallation>("/installation"),
  installer: (ids: string[], conditions: string[] = []) =>
    fetchJSON<VueInstallation>("/installation/installer", { method: "POST", body: JSON.stringify({ ids, conditions }) }),
  lot: (lot: string) =>
    fetchJSON<VueInstallation>("/installation/installer", { method: "POST", body: JSON.stringify({ lot }) }),
  client: (pays: string, usage: string) =>
    fetchJSON<VueInstallation>("/installation/client", { method: "POST", body: JSON.stringify({ pays, usage }) }),
  sePresenter: (prenom: string, ville: string) =>
    fetchJSON<VueInstallation>("/installation/identite", { method: "POST", body: JSON.stringify({ prenom, ville }) }),
  arreter: () => fetchJSON<VueInstallation>("/installation/arreter", { method: "POST" }),
  retirer: (id: string) =>
    fetchJSON<VueInstallation>("/installation/retirer", { method: "POST", body: JSON.stringify({ id }) }),
  redemarrer: () => fetchJSON<{ redemarre: boolean }>("/installation/redemarrer", { method: "POST" }),
  accueilVu: () => fetchJSON<{ accueil_vu: boolean }>("/installation/accueil", { method: "POST" }),
};
