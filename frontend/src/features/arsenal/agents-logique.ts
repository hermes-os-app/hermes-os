/** Dérivations du registre des agents — pures, pour qu'un test nomme ce
 *  qu'elles refusent de faire.
 *
 *  HOS-236 : `GET /agents` rend `success_rate: 100.0` avec `total_tasks: 0`,
 *  un agent qui n'a jamais rien fait rapporté parfait. Zéro tâche n'est pas
 *  cent pour cent : c'est « jamais mesuré ». */
import type { Agent, AgentStatus, CollaborationMessage } from "@/types/hermes";

export const LIBELLE_ETAT: Record<string, string> = {
  CREATED: "créé", STARTING: "démarre", READY: "prêt", BUSY: "au travail", PAUSED: "en pause",
  COMPLETED: "terminé", FAILED: "en échec", STOPPING: "s'arrête", STOPPED: "arrêté", RECOVERING: "reprend",
};

export const libelleEtat = (status: string) => LIBELLE_ETAT[status] ?? status.toLowerCase();

/** Vivant = braise ; défaut = alarme ; le reste dort. */
export function ton(status: AgentStatus | string): "v" | "a" | undefined {
  if (status === "BUSY" || status === "STARTING" || status === "RECOVERING") return "v";
  if (status === "FAILED") return "a";
  return undefined;
}

export function resume(agents: Agent[]) {
  const n = (s: AgentStatus) => agents.filter((a) => a.status === s).length;
  return {
    total: agents.length,
    prets: n("READY"), occupes: n("BUSY"), enEchec: n("FAILED"), enPause: n("PAUSED"),
    arretes: n("STOPPED") + n("STOPPING"),
    echecs: agents.filter((a) => (a.failed_tasks ?? 0) > 0).map((a) => a.name),
  };
}

/** Taux de réussite, ou `null` quand l'agent n'a jamais rien exécuté. */
export function tauxMesure(a: Agent): number | null {
  return a.total_tasks ? (a.success_rate ?? null) : null;
}

/** Les demandes reçues par un agent, par expéditeur — lues sur les messages
 *  de collaboration réels, jamais reconstituées. */
export function demandesRecues(messages: CollaborationMessage[], nom: string) {
  const t = new Map<string, number>();
  for (const m of messages) {
    if (m.to_agent === nom) t.set(m.from_agent, (t.get(m.from_agent) ?? 0) + 1);
  }
  return [...t.entries()].map(([de, n]) => ({ de, n })).sort((a, b) => b.n - a.n);
}

const CAPACITES: Record<string, string> = {
  security_audit: "audit de sécurité", code_generation: "écriture de code", code_review: "revue de code", data_processing: "traitement de données",
  analysis: "analyse", chat: "conversation", design: "conception", research: "recherche", vision: "lecture d'images", ocr: "lecture de documents",
};
/** « security_audit » → « audit de sécurité ». */
export const nomCapacite = (id: string) => CAPACITES[id.toLowerCase()] ?? id.replace(/_/g, " ").toLowerCase();
