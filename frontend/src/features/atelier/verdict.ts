import type { EtatFactory, TravailFactory } from "@/services/client";

/** Le verdict de la preuve disque d'un travail : ce que le workspace montre, jamais ce que le modèle a dit.
 *  `echoue` : le travail n'a pas abouti (échoué, annulé) — il n'a donc pas de preuve à juger. */
export type Verdict = "verifie" | "partiel" | "contredit" | "non_mesure" | "echoue";

export const LIBELLE_VERDICT: Record<Verdict, string> = {
  verifie: "Vérifié",
  partiel: "Partiel",
  contredit: "Contredit",
  non_mesure: "Non vérifié",
  echoue: "Échoué",
};

export function verdictDe(t: Pick<TravailFactory, "statut" | "changements">): Verdict {
  if (t.statut === "FAILED" || t.statut === "CANCELLED") return "echoue";
  switch (t.changements?.qualite) {
    case "verifiee": return "verifie";
    case "partielle": return "partiel";
    case "contredite": return "contredit";
    default: return "non_mesure";
  }
}

/** Les chemins du cumul des changements, tels que mesurés sur le disque (`changements.verification`). */
export function compteChangements(t: Pick<TravailFactory, "changements">): { crees: number; modifies: number; supprimes: number } | null {
  const v = t.changements?.verification;
  if (!v) return null;
  return { crees: v.created?.length ?? 0, modifies: v.modified?.length ?? 0, supprimes: v.deleted?.length ?? 0 };
}

/** Encore dans la chaîne : ni terminé, ni échoué, ni annulé. */
export function estEtatActif(statut: EtatFactory): boolean {
  return statut !== "COMPLETED" && statut !== "FAILED" && statut !== "CANCELLED";
}
