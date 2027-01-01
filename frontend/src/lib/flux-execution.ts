/**
 * Le fil d'une exécution côté navigateur : fusion, trous, état réseau.
 *
 * Logique pure, sans React, pour être testée telle qu'elle tourne. Trois
 * règles, toutes issues du même principe — ne jamais présenter une image
 * incomplète ou ancienne comme si elle était à jour :
 *
 * 1. une entrée se reconnaît à son `seq` (continu par exécution) : la
 *    relecture et le direct peuvent se chevaucher, jamais se dupliquer ;
 * 2. un trou dans la suite des `seq` se **voit** — on le comble en relisant
 *    le journal à partir du dernier numéro sûr ;
 * 3. une exécution terminée, annulée ou interrompue n'est pas « en direct »,
 *    même si la socket est ouverte : rien ne la fait plus avancer.
 */
import type { EntreeJournal, GenreEntree, PhaseExecution } from "@/types/execution";

export type EtatReseau =
  | "live"
  | "reconnexion"
  | "deconnecte"
  | "evenements_manquants"
  | "relecture";

/** Fusionne des entrées, sans doublon, triées par `seq`. */
export function fusionner(existantes: EntreeJournal[], nouvelles: EntreeJournal[]): EntreeJournal[] {
  if (nouvelles.length === 0) return existantes;
  const parSeq = new Map<number, EntreeJournal>();
  for (const e of existantes) parSeq.set(e.seq, e);
  for (const e of nouvelles) parSeq.set(e.seq, e);
  return [...parSeq.values()].sort((a, b) => a.seq - b.seq);
}

/** Le plus grand `seq` tel que tout ce qui précède est présent. */
export function dernierSeqContinu(entrees: EntreeJournal[]): number {
  let attendu = 1;
  for (const e of entrees) {
    if (e.seq === attendu) attendu += 1;
    else if (e.seq > attendu) break;
  }
  return attendu - 1;
}

/** Les numéros manquants entre 1 et le plus grand `seq` reçu. */
export function trous(entrees: EntreeJournal[]): number[] {
  if (entrees.length === 0) return [];
  const presents = new Set(entrees.map((e) => e.seq));
  const max = entrees[entrees.length - 1].seq;
  const manquants: number[] = [];
  for (let s = 1; s <= max; s += 1) if (!presents.has(s)) manquants.push(s);
  return manquants;
}

const PHASES_FIGEES = new Set(["terminee", "echouee", "annulee", "interrompue"]);

/** L'exécution peut-elle encore produire des entrées dans ce processus ? */
export function phaseVivante(phase: PhaseExecution | undefined, vivant: boolean | undefined): boolean {
  if (!phase) return false;
  if (PHASES_FIGEES.has(phase)) return false;
  if (phase === "preparation") return false;
  return vivant !== false;
}

export function etatReseau(args: {
  socket: "connecting" | "open" | "closed";
  dejaOuverte: boolean;
  phase: PhaseExecution | undefined;
  vivant: boolean | undefined;
  manquants: number;
}): EtatReseau {
  if (!phaseVivante(args.phase, args.vivant)) return "relecture";
  if (args.socket === "closed") return args.dejaOuverte ? "reconnexion" : "deconnecte";
  if (args.socket === "connecting") return args.dejaOuverte ? "reconnexion" : "deconnecte";
  if (args.manquants > 0) return "evenements_manquants";
  return "live";
}

export const LIBELLES_RESEAU: Record<EtatReseau, string> = {
  live: "En direct",
  reconnexion: "Reconnexion…",
  deconnecte: "Déconnecté",
  evenements_manquants: "Événements manquants — relecture en cours",
  relecture: "Relecture (rien ne tourne)",
};

export const ICONES_GENRE: Record<GenreEntree, string> = {
  comprehension: "🧠",
  plan: "🗺",
  routage: "🧭",
  bascule: "🔄",
  outil: "🔧",
  modification: "✏️",
  test: "🧪",
  aegis: "🛡",
  attente: "⏳",
  reprise: "↻",
  resultat: "✅",
  erreur: "⚠️",
  cycle: "•",
};

export const LIBELLES_GENRE: Record<GenreEntree, string> = {
  comprehension: "Compréhension",
  plan: "Plan",
  routage: "Routage",
  bascule: "Bascule",
  outil: "Outil",
  modification: "Modification",
  test: "Vérification",
  aegis: "Aegis",
  attente: "Attente",
  reprise: "Reprise",
  resultat: "Résultat",
  erreur: "Erreur",
  cycle: "Cycle",
};

export function iconeGenre(genre: string): string {
  return (ICONES_GENRE as Record<string, string>)[genre] ?? "•";
}

export const LIBELLES_PHASE: Record<string, string> = {
  preparation: "Préparation",
  planification: "Planification",
  en_cours: "En cours",
  attente_approbation: "Attente d'accord",
  pause: "En pause",
  interrompue: "Interrompue",
  terminee: "Terminée",
  echouee: "Échouée",
  annulee: "Annulée",
};

export function variantePhase(
  phase: string,
): "default" | "success" | "warning" | "danger" | "info" | "purple" {
  switch (phase) {
    case "terminee": return "success";
    case "echouee": case "interrompue": return "danger";
    case "attente_approbation": case "pause": return "warning";
    case "en_cours": case "planification": return "info";
    case "annulee": return "default";
    default: return "purple";
  }
}
