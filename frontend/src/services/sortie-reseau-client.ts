/**
 * Sortie réseau du terminal isolé (décision du 2026-10-21) : un proxy à liste
 * blanche et journal. L'agent n'a aucun outil qui atteigne ces routes.
 */

import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface EtatSortieDTO {
  docker: boolean;
  reseau: boolean;
  reseau_interne: boolean;
  proxy: boolean;
  reseaux_du_proxy: string[];
  /** Réseau interne ET proxy rattaché au bridge : sinon le terminal reste sans réseau. */
  pret: boolean;
}

export interface SortieReseauDTO {
  etat: EtatSortieDTO;
  livres: string[];
  ajoutes: string[];
  ports: number[];
}

export interface RequeteJournalDTO {
  t: string;
  hote: string;
  port: number;
  decision: "autorise" | "refus";
  raison: string;
}

export interface TerminalDockerDTO {
  id: string; nom: string; session: string; age_s: number;
  /** Consommation réelle (`docker stats`), pas le plafond configuré. */
  memoire_utilisee_octets: number;
  /** Faux = plus de session ACP vivante derrière : le ramasse-miettes le retirera. */
  vivant: boolean;
}

export interface PortExposeDTO { nom: string; session: string; port: number; url: string }

export interface CacheDTO { nom: string; existe: boolean; taille: string }

// Chemins écrits en entier à chaque appel : le garde-fou d'orphelins
// (test_pas_de_backend_orphelin) ne retrouve un appelant que dans un littéral complet.
async function appel<T>(chemin: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${chemin}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) throw await refusDe(res);
  return res.json();
}

export const sortieReseauClient = {
  lire: () => appel<SortieReseauDTO>("/securite/sortie-reseau"),
  ajouter: (domaine: string) =>
    appel<{ domaine: string }>("/securite/sortie-reseau/domaines", { method: "POST", body: JSON.stringify({ domaine }) }),
  retirer: (domaine: string) =>
    appel<{ domaine: string; retire: boolean }>(`/securite/sortie-reseau/domaines/${encodeURIComponent(domaine)}`, { method: "DELETE" }),
  terminaux: () => appel<{ demon: boolean; terminaux: TerminalDockerDTO[]; memoire_utilisee_totale_octets: number }>("/securite/sortie-reseau/terminaux"),
  ports: () => appel<{ ports: PortExposeDTO[] }>("/securite/sortie-reseau/ports"),
  exposerPort: (session: string, port: number) =>
    appel<PortExposeDTO>("/securite/sortie-reseau/ports", { method: "POST", body: JSON.stringify({ session, port }) }),
  retirerPort: (p: PortExposeDTO) =>
    appel<{ retire: boolean }>(`/securite/sortie-reseau/ports/${encodeURIComponent(p.session)}/${p.port}`, { method: "DELETE" }),
  journal: (n = 100) => appel<{ requetes: RequeteJournalDTO[] }>(`/securite/sortie-reseau/journal?n=${n}`),
  caches: () => appel<{ caches: CacheDTO[] }>("/securite/sortie-reseau/caches"),
  purgerCaches: () => appel<{ retires: string[]; restants: string[] }>("/securite/sortie-reseau/caches", { method: "DELETE" }),
};
