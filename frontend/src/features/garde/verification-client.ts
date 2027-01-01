/** « Vérifier Hermes OS » (audit A16) : la commande `python -m backend.diagnostic`, depuis l'écran. Lecture seule. */

import { refusDe } from "@/services/erreur-api";

const RACINE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";
const CHEMIN = "/system/verification-generale";
const CHEMIN_REPARER = "/system/verification-generale/reparer";

export interface ConstatHermes {
  domaine: string; sujet: string; titre: string; statut: "echec" | "alerte" | "ok"; raison: string; action: string;
  /** Un service arrêté que l'écran sait relancer. */
  reparable?: boolean;
}
export interface VerificationHermes {
  verifie_a: number; duree_s: number; bilan: { echec: number; alerte: number; ok: number }; constats: ConstatHermes[];
}

/** Le backend en service date d'avant l'écran : la route arrive à son prochain démarrage, ce n'est pas une panne. */
export class RouteAbsente extends Error {
  constructor() { super("Hermes OS doit redémarrer une fois pour connaître cette vérification."); }
}

async function appeler(methode: "GET" | "POST", chemin = CHEMIN, corps?: unknown): Promise<VerificationHermes | null> {
  const r = await fetch(`${RACINE}${chemin}`, { method: methode, headers: { "Content-Type": "application/json" }, body: corps ? JSON.stringify(corps) : undefined });
  if (r.status === 404 || r.status === 405) throw new RouteAbsente();
  if (!r.ok) throw await refusDe(r);
  return ((await r.json()) as { dernier: VerificationHermes | null }).dernier;
}

export const verificationHermes = { dernier: () => appeler("GET"), lancer: () => appeler("POST"), reparer: (sujet: string) => appeler("POST", CHEMIN_REPARER, { sujet }) };
