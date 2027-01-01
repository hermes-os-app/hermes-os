/**
 * §9.4 — clés d'API (écriture seule) et modèles cloud servis par Hermes Agent.
 *
 * Aucune réponse ne porte de clé : l'état dit « configurée », le verdict du
 * fournisseur et une empreinte de 12 caractères, rien d'autre. Le champ de
 * saisie est vidé dès l'envoi.
 */

import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export type VerdictCle = "absente" | "non_verifiee" | "valide" | "invalide" | "injoignable";

export interface EtatCleDTO {
  service: string;
  nom: string;
  payant: boolean;
  configuree: boolean;
  verdict: VerdictCle;
  detail: string;
  verifiee_le: string;
  empreinte: string;
}

export interface ModeleCloudDTO {
  /** `<service>:<modèle>`, ce que `modele_cloud` attend. */
  id: string;
  nom: string;
  contexte: number;
}

export interface ServiceCloudDTO {
  service: string;
  nom: string;
  payant: boolean;
  /** Clé API classique ou authentification par abonnement. */
  mode_authentification?: "cle_api" | "abonnement";
  configuree: boolean;
  ouvert: boolean;
  /** Pourquoi il ne l'est pas : clé absente, payant sans plafond… */
  raison: string;
  modeles: ModeleCloudDTO[];
}

async function appel<T>(chemin: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${chemin}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) throw await refusDe(res);
  return res.json();
}

export const clesClient = {
  lister: () => appel<{ services: EtatCleDTO[]; fichier: string }>("/cles"),
  enregistrer: (service: string, cle: string) =>
    appel<EtatCleDTO>(`/cles/${encodeURIComponent(service)}`, {
      method: "PUT",
      body: JSON.stringify({ cle }),
    }),
  verifier: (service: string) =>
    appel<EtatCleDTO>(`/cles/${encodeURIComponent(service)}/verifier`, { method: "POST" }),
  retirer: (service: string) =>
    appel<EtatCleDTO>(`/cles/${encodeURIComponent(service)}`, { method: "DELETE" }),
  modelesCloud: () => appel<{ services: ServiceCloudDTO[] }>("/cles/modeles-cloud"),
};
