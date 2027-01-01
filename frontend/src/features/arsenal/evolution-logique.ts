/** Dérivations pures de l'onglet Évolution. Rien n'est mesuré ici : ce
 *  fichier range ce que le journal d'intelligence et le moteur d'évolution
 *  ont déjà rendu. Les distinctions que l'écran tient, chacune née d'un faux
 *  succès : inconnu ≠ zéro · estimé ≠ mesuré · approuvé ≠ appliqué ·
 *  appliqué ≠ vérifié. */
import type { EvolutionAction, EvolutionStatus, IntelDecisionSummaryDTO, IntelEvolutionDTO } from "@/services/client";

/** Une valeur absente s'écrit « non mesuré », jamais 0. */
export function fmt(v: number | null | undefined, format?: (n: number) => string, inconnu = "non mesuré"): string {
  if (v === null || v === undefined || Number.isNaN(v)) return inconnu;
  return format ? format(v) : String(v);
}
export const pct = (n: number) => `${(n * 100).toFixed(0)} %`;

export const STATUTS: Record<EvolutionStatus, string> = {
  detected: "détecté",
  simulated: "simulé",
  approved: "approuvé, pas encore appliqué",
  applied: "appliqué, pas encore vérifié",
  verified: "vérifié",
  rolled_back: "défait",
  rejected: "rejeté",
  failed: "échec",
};

export const BASES: Record<string, string> = {
  MEASURED: "mesuré", ESTIMATED: "estimé", ESTIMATE_ONLY: "projection", NOT_MEASURED: "non mesuré",
  PENDING: "en attente", REPLAY_ON_JOURNAL: "rejeu", HEURISTIC_ESTIMATE: "estimation du moteur",
};
export const base = (b: string | null | undefined) => BASES[(b || "NOT_MEASURED").toUpperCase()] ?? String(b).toLowerCase();

export const VERDICTS_CALIBRATION: Record<string, string> = {
  insufficient_data: "pas assez de décisions jugées",
  over_confident: "surconfiant",
  under_confident: "sous-confiant",
  well_calibrated: "bien calibré",
  miscalibrated: "mal calibré",
};

/** Les gestes possibles depuis un statut — miroir des transitions du
 *  journal ; le serveur refuse de toute façon ce qui n'est pas permis. */
export function gestes(p: IntelEvolutionDTO): EvolutionAction[] {
  switch (p.status) {
    case "detected": return p.kind === "scoring_policy" ? ["simulate", "reject"] : ["approve", "reject"];
    case "simulated": return ["validate", "approve", "reject"];
    case "approved": return p.applicable ? ["apply", "reject"] : ["reject"];
    case "applied": return ["verify", "rollback"];
    case "verified": return ["rollback"];
    default: return [];
  }
}
export const LIBELLES_GESTES: Record<EvolutionAction, string> = {
  simulate: "Rejouer", validate: "Consulter Aegis", approve: "Approuver", reject: "Rejeter",
  apply: "Appliquer", verify: "Vérifier", rollback: "Défaire",
};
/** Les gestes qui engagent : ils exigent le nom de l'opérateur. */
export const GESTES_NOMMES: readonly EvolutionAction[] = ["approve", "reject", "apply", "rollback"];

export interface Ecluse { cle: string; etiquette: string; sous: string; n: number | null }

/** La chaîne détecter → vérifier, comptée sur les propositions du journal.
 *  Chaque étape est cumulative et lue sur un fait du dossier (une simulation
 *  enregistrée, une décision d'Aegis, une vérification), jamais déduite du
 *  seul statut d'une étape voisine. `runs` est le nombre de runs réels
 *  mesurés, `null` tant qu'il est inconnu. */
export function ecluses(propositions: readonly IntelEvolutionDTO[], runs: number | null): Ecluse[] {
  const ouvertes = propositions.filter((p) => p.status !== "rejected");
  return [
    { cle: "collecter", etiquette: "Collecter", sous: "runs réels", n: runs },
    { cle: "detecter", etiquette: "Détecter", sous: "signaux", n: propositions.length },
    { cle: "proposer", etiquette: "Proposer", sous: "non rejetées", n: ouvertes.length },
    { cle: "simuler", etiquette: "Simuler", sous: "rejouées à blanc", n: propositions.filter((p) => !!p.simulation).length },
    {
      cle: "appliquer", etiquette: "Valider · appliquer", sous: "ton accord",
      n: propositions.filter((p) => ["approved", "applied", "verified", "rolled_back"].includes(p.status) || !!p.validation).length,
    },
    {
      cle: "verifier", etiquette: "Vérifier · rétablir", sous: "après coup",
      n: propositions.filter((p) => p.status === "verified" || p.status === "rolled_back" || !!p.verification).length,
    },
  ];
}

/** La phrase du constat. « Appliqué » ne se dit que d'une proposition dont le
 *  statut est appliqué ou vérifié. */
export function constat(propositions: readonly IntelEvolutionDTO[]): string {
  const n = propositions.length;
  if (n === 0) return "Aucun signal détecté";
  const appliquees = propositions.filter((p) => p.status === "applied" || p.status === "verified").length;
  const signaux = `${n} ${n > 1 ? "signaux" : "signal"} détecté${n > 1 ? "s" : ""}`;
  if (appliquees === 0) return `${signaux}, aucun encore appliqué`;
  return `${signaux}, ${appliquees} appliqué${appliquees > 1 ? "s" : ""}`;
}

export type Jugement = "dérogation" | "réussi" | "échoué" | "non jugée";
/** Une décision sans issue enregistrée est « non jugée » : le journal ne dit
 *  pas qu'elle est en cours, et on ne l'affirme pas à sa place. */
export function jugement(d: IntelDecisionSummaryDTO): Jugement {
  if (!d.outcome) return "non jugée";
  if (d.outcome.override) return "dérogation";
  if (d.outcome.success === true) return "réussi";
  if (d.outcome.success === false) return "échoué";
  return "non jugée";
}

export function jourHeure(epoch: number, maintenant = Date.now()): string {
  const d = new Date(epoch * 1000);
  const mm = new Date(maintenant);
  const memeJour = d.toDateString() === mm.toDateString();
  if (memeJour) return d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const hier = new Date(maintenant - 86_400_000);
  if (d.toDateString() === hier.toDateString()) return "hier";
  return d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" });
}

/** Le détecteur écrit en anglais et repose la même alerte à chaque passage : 200 signaux le 2026-12-23, pour deux constats.
 *  Chaque motif rend la phrase, et la valeur relevée ce jour-là. */
const duree = (ms: number) => { const s = Math.round(ms / 1000); return s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")}` : `${s} s`; };
const taux = (n: number) => `${n.toLocaleString("fr-FR", { maximumFractionDigits: 0 })} %`;
const SIGNAUX: readonly [RegExp, string, (n: number) => string][] = [
  [/^Agent success rate low(?:: ([\d.]+)%)?/, "Les agents ratent trop de tâches", (n) => `${taux(n)} de réussite`],
  [/^Agent avg duration high(?:: ([\d.]+)ms)?/, "Les agents mettent trop de temps", (n) => `${duree(n)} en moyenne`],
  [/^Runtime latency too high(?:: ([\d.]+)ms)?/, "Le moteur répond trop lentement", (n) => `${duree(n)} en moyenne`],
  [/^Runtime error rate high(?:: ([\d.]+)%)?/, "Le moteur fait trop d'erreurs", (n) => `${taux(n)} d'erreurs`],
  [/^Model score low(?:: ([\d.]+))?/, "Un modèle est mal noté", (n) => `note ${n.toLocaleString("fr-FR")}`],
  [/^High skill unused ratio(?:: ([\d.]+)%)?/, "Beaucoup de compétences ne servent jamais", (n) => `${taux(n)} inutilisées`],
  [/^Skill success rate low(?:: ([\d.]+)%)?/, "Les compétences échouent trop souvent", (n) => `${taux(n)} de réussite`],
  [/^High blocked missions(?:: ([\d.]+))?/, "Trop de missions restent bloquées", (n) => `${n} bloquées`],
  [/^High mission repeat rate(?:: ([\d.]+)%)?/, "Trop de missions sont refaites", (n) => `${taux(n)} refaites`],
  [/^Memory hit rate low(?:: ([\d.]+)%)?/, "La mémoire retrouve trop peu de choses", (n) => `${taux(n)} de rappels utiles`],
  [/^High memory prune rate(?:: ([\d.]+)%)?/, "La mémoire oublie trop", (n) => `${taux(n)} effacés`],
];

/** Un titre inconnu reste tel que le serveur l'écrit : jamais traduit à moitié. */
export function lireSignal(titre: string): { phrase: string; valeur: string | null } {
  for (const [motif, phrase, dire] of SIGNAUX) {
    const m = titre.match(motif);
    if (m) return { phrase, valeur: m[1] == null ? null : dire(Number(m[1])) };
  }
  return { phrase: titre, valeur: null };
}

export interface GroupeSignaux { cle: string; phrase: string; statut: EvolutionStatus; propositions: IntelEvolutionDTO[] }

/** Le même constat, au même stade, en une ligne ; le plus récent d'abord. */
export function grouperSignaux(propositions: readonly IntelEvolutionDTO[]): GroupeSignaux[] {
  const groupes = new Map<string, GroupeSignaux>();
  for (const p of propositions) {
    const { phrase } = lireSignal(p.title), cle = `${phrase}|${p.status}|${p.applicable}`;
    const g = groupes.get(cle) ?? { cle, phrase, statut: p.status, propositions: [] };
    g.propositions.push(p);
    groupes.set(cle, g);
  }
  for (const g of groupes.values()) g.propositions.sort((a, b) => b.created_at - a.created_at);
  return [...groupes.values()].sort((a, b) => b.propositions.length - a.propositions.length);
}
