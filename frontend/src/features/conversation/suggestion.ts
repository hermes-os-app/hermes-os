import type { PlanAgent } from "@/services/conversation-stream";
import { planInacheve } from "./preuve-du-tour";

/** La suite la plus probable, proposée en gris dans la zone vide et acceptée par Tab (2026-12-23).
 *
 *  Tirée de la réponse elle-même, sans rien demander au modèle : une seconde génération après chaque tour coûterait
 *  quelques secondes de carte et ferait perdre à Tiel son contexte lu (il ne revient pas en arrière). */
export function suiteProbable(d: {
  reponse: string; erreur?: boolean; plan?: PlanAgent | null; modePlan: boolean; fichiers: number; verifie: boolean;
}): string {
  if (d.erreur || !d.reponse.trim()) return "";
  if (d.modePlan) return "Exécute le plan que tu viens de proposer.";
  // La dernière question de la réponse, si elle propose de faire quelque chose.
  const fin = d.reponse.trim().slice(-400);
  const offre = fin.match(/(?:veux-tu|voulez-vous|souhaites-tu|souhaitez-vous|dois-je|je peux aussi)\b([^?.\n]*)\?/i);
  if (offre) return "Oui, fais-le.";
  if (d.plan && planInacheve(d.plan)) return "Reprends le plan là où il s'est arrêté.";
  if (d.fichiers > 0 && !d.verifie) return "Vérifie que ça marche, puis dis-moi ce que tu as testé.";
  return "";
}
