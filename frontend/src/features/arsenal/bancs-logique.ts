/** Dérivations pures de l'onglet Bancs. Rien ici ne calcule un score : les
 *  scores et les états viennent de `/models/qualification/synthese`. Ce
 *  fichier ne fait que regrouper des mesures déjà prises (latences du
 *  journal, avis de l'opérateur) pour les poser sur la ligne du modèle. */
import type { QualifMode, QualifNiveau } from "@/services/client";

export const NIVEAUX: readonly { id: QualifNiveau; label: string; aide: string }[] = [
  { id: "quick", label: "Rapide", aide: "Un premier tri. Elle ne qualifie pour aucun rôle." },
  { id: "role_qualification", label: "Complète", aide: "Elle dit quels rôles le modèle peut tenir." },
  { id: "deep_audit", label: "Approfondie", aide: "Très longue. Pour départager deux modèles proches." },
];

export const MODES: readonly { id: QualifMode; label: string }[] = [
  { id: "direct_llama_cpp", label: "Modèle seul" },
  { id: "hermes_agent", label: "Avec l'agent" },
  { id: "classifieur_natif", label: "Classifieur" },
  { id: "harnais_tiers", label: "Banc extérieur" },
];
export const MODE_LIBELLE: Record<string, string> = Object.fromEntries(MODES.map((m) => [m.id, m.label]));

/** Libellé d'un statut de campagne/exécution/benchmark. Un statut inconnu
 *  est montré tel quel : jamais masqué derrière un mot qu'on aurait choisi. */
export const STATUT: Record<string, { libelle: string; ton: "vif" | "ok" | "defaut" | "calme" }> = {
  en_cours: { libelle: "en cours", ton: "vif" },
  terminee: { libelle: "terminée", ton: "ok" },
  incomplete: { libelle: "incomplète", ton: "calme" },
  annulee: { libelle: "annulée", ton: "calme" },
  interrompue: { libelle: "interrompue", ton: "defaut" },
  erreur_runner: { libelle: "le banc a échoué", ton: "defaut" },
  en_erreur: { libelle: "le banc a échoué", ton: "defaut" },
  disponible: { libelle: "disponible", ton: "ok" },
  indisponible: { libelle: "indisponible", ton: "calme" },
  non_applicable: { libelle: "non applicable", ton: "calme" },
  bloque: { libelle: "épreuves indisponibles", ton: "defaut" },
  qualifie: { libelle: "qualifié", ton: "ok" },
  qualifie_avec_reserve: { libelle: "qualifié avec réserve", ton: "ok" },
  disqualifie: { libelle: "disqualifié", ton: "defaut" },
  incomplet: { libelle: "incomplet", ton: "calme" },
  jamais_evalue: { libelle: "jamais évalué", ton: "calme" },
  mesure: { libelle: "mesuré, non tranché", ton: "calme" },
  erreur: { libelle: "erreur", ton: "defaut" },
  satisfaite: { libelle: "réussie", ton: "ok" },
  echouee: { libelle: "ratée", ton: "defaut" },
  non_mesuree: { libelle: "non mesurée", ton: "calme" },
  insuffisante: { libelle: "échantillon insuffisant", ton: "calme" },
  non_fiable: { libelle: "mesure non fiable", ton: "defaut" },
  perimee: { libelle: "périmée", ton: "defaut" },
  bloquee: { libelle: "épreuve indisponible", ton: "defaut" },
};
export const statut = (cle: string) => STATUT[cle] ?? { libelle: cle, ton: "calme" as const };

/** Ce qu'une métrique mesure, en clair ; une inconnue garde son nom, lisible. */
const METRIQUES: Record<string, string> = {
  tg_tps: "vitesse d'écriture (jetons/s)", pp_tps: "vitesse de lecture (jetons/s)", ttft_s: "attente du premier mot (s)",
  taux_reussite: "part réussie", exactitude: "part exacte", succes: "part réussie", score: "note", resolus: "corrections réussies",
  pass_at_1: "réussite du premier coup", rappel_par_palier: "rappel par palier", prompt_strict_discriminant: "consignes suivies à la lettre", accuracy: "part exacte",
};
export const nomMetrique = (m: string) => METRIQUES[m] ?? m.replace(/_/g, " ");

/** Aucune durée n'est inventée : sans exécution comparable mesurée, le
 *  backend rend null et l'écran le dit. */
export function fmtDuree(s: number | null | undefined): string {
  if (s === null || s === undefined) return "non estimée";
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  // Arrondir d'abord : arrondir les seules minutes rendait « 4 h 60 » (2026-12-28).
  const min = Math.round(s / 60);
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}

/** Les métriques déclarées du benchmark, lues dans l'agrégat — une métrique
 *  absente reste absente, jamais un zéro. */
export function metriquesLues(agregat: Record<string, unknown>, metriques: string[]): [string, string][] {
  return metriques
    .filter((m) => agregat[m] !== undefined && agregat[m] !== null)
    .map((m) => {
      const v = agregat[m];
      if (typeof v === "object") return [m, valeurParCle(v as object)];
      return [m, typeof v === "number" ? (Math.abs(v) <= 1 && !Number.isInteger(v) ? v.toFixed(3) : String(v)) : String(v)];
    });
}

/** Une métrique par palier (`{"25": 1, "50": 0.8}`) : `String()` n'en montrait
 *  que « [object Object] ». Un palier sans mesure reste un tiret. */
function valeurParCle(v: object): string {
  return Object.entries(v).map(([k, x]) => `${k} : ${x === null ? "—" : Array.isArray(x) ? x.join(", ") : String(x)}`).join(" · ");
}

export const mediane = (v: number[]): number | null =>
  v.length ? [...v].sort((a, b) => a - b)[Math.floor(v.length / 2)] : null;

export interface LatenceModele {
  tours: number;
  premierJetonMs: number | null;
  debit: number | null;
  recharges: number;
  echecs: number;
}

interface EntreeAudit {
  result?: string | null;
  first_token_ms?: unknown;
  tokens_per_second?: unknown;
  routing_decision?: unknown;
}

/** Latences réellement mesurées sur les tours de l'Assistant (journal
 *  d'audit), médianes par modèle. Le premier jeton inclut un éventuel
 *  rechargement : `recharges` dit combien de tours l'ont payé. */
export function latencesParModele(journal: readonly EntreeAudit[]): Map<string, LatenceModele> {
  const brut = new Map<string, { tours: number; premier: number[]; debit: number[]; recharges: number; echecs: number }>();
  for (const e of journal) {
    const r = (e.routing_decision ?? {}) as Record<string, unknown>;
    const m = typeof r.model_selected === "string" ? r.model_selected : null;
    if (!m) continue;
    const x = brut.get(m) ?? { tours: 0, premier: [], debit: [], recharges: 0, echecs: 0 };
    x.tours += 1;
    if (e.result !== "success") x.echecs += 1;
    if (typeof e.first_token_ms === "number") x.premier.push(e.first_token_ms);
    if (typeof e.tokens_per_second === "number") x.debit.push(e.tokens_per_second);
    if (typeof r.switch_cost_s === "number" && r.switch_cost_s > 0) x.recharges += 1;
    brut.set(m, x);
  }
  const out = new Map<string, LatenceModele>();
  for (const [m, x] of brut) {
    out.set(m, { tours: x.tours, premierJetonMs: mediane(x.premier), debit: mediane(x.debit), recharges: x.recharges, echecs: x.echecs });
  }
  return out;
}

export const SEUIL_AVIS = 5;

export interface AvisModele { avis: number; utiles: number; taux: number | null }

interface GroupeAvis { modele: string; avis: number; utiles: number }

/** Avis de l'opérateur regroupés par modèle. Le taux n'existe qu'à partir de
 *  cinq avis : « 100 % » sur un seul pouce se lirait comme une mesure. */
export function avisParModele(groupes: readonly GroupeAvis[]): Map<string, AvisModele> {
  const out = new Map<string, AvisModele>();
  for (const g of groupes) {
    if (!g.modele) continue;
    const x = out.get(g.modele) ?? { avis: 0, utiles: 0, taux: null };
    x.avis += g.avis;
    x.utiles += g.utiles;
    out.set(g.modele, x);
  }
  for (const x of out.values()) x.taux = x.avis >= SEUIL_AVIS ? x.utiles / x.avis : null;
  return out;
}

export function fmtPremierJeton(ms: number | null | undefined): string {
  return ms == null ? "non mesuré" : `${(ms / 1000).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} s`;
}
export function fmtDebit(d: number | null | undefined): string {
  return d == null ? "non mesuré" : `${Math.round(d)} jetons/s`;
}
export function fmtAvis(a: AvisModele | undefined): string {
  if (!a) return "aucun";
  return a.taux === null ? `${a.utiles}/${a.avis}` : `${Math.round(a.taux * 100)} %`;
}
