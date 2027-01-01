import type { KnowledgeNode, ReponseRecherche } from "@/types/hermes";
import { instantMetadonnees } from "./outils";

/** Instant de création d'un nœud, ou `null` : sans date, il ne se rejoue pas, il reste dans l'anneau. */
export function instantCreation(n: KnowledgeNode): number | null {
  const v = (n.metadata as Record<string, unknown> | undefined)?.cree_le;
  const t = typeof v === "string" ? Date.parse(v) : NaN;
  return Number.isNaN(t) ? null : t;
}

/** « Remonter le temps » : la mémoire telle qu'elle était à `instant`. Un nœud créé après n'existe pas
 *  encore ; l'âge se recompte depuis sa dernière activité connue *avant* cet instant (créations + usages). */
export function agesAu(noeuds: KnowledgeNode[], activite: Map<string, number>, instant: number): Map<string, number | null> {
  const sortie = new Map<string, number | null>();
  for (const n of noeuds) {
    const cree = instantCreation(n);
    if (cree !== null && cree > instant) continue;
    const derniere = activite.get(n.id) ?? instantMetadonnees(n.metadata as Record<string, unknown> | undefined);
    sortie.set(n.id, derniere === null || derniere === undefined ? null : Math.max(0, (instant - Math.min(derniere, instant)) / 3_600_000));
  }
  return sortie;
}

/** Début de la frise : la plus ancienne création connue. */
export function premiereCreation(noeuds: KnowledgeNode[]): number | null {
  let min: number | null = null;
  for (const n of noeuds) { const t = instantCreation(n); if (t !== null && (min === null || t < min)) min = t; }
  return min;
}

/** « Lentille de rappel » : ce que `memory_search` rendrait, mis en correspondance avec les nœuds de la
 *  scène. Score 0..1 : le score du genre quand il existe (normalisé par le meilleur), sinon le rang. */
export function lentilleDe(rep: Pick<ReponseRecherche, "results">, ids: Set<string>): Map<string, number> {
  const rs = rep.results;
  const maxScore = Math.max(0, ...rs.map((r) => (typeof r.score === "number" ? r.score : 0)));
  const sortie = new Map<string, number>();
  for (const r of rs) {
    const cands = [r.source.node_id, r.source.memory_id && `memory:long:${r.source.memory_id}`, r.source.hos_id, r.id];
    const id = cands.find((c): c is string => !!c && ids.has(c));
    if (!id) continue;
    const s = typeof r.score === "number" && maxScore > 0 ? r.score / maxScore : 1 / (1 + r.rang * 0.25);
    sortie.set(id, Math.max(sortie.get(id) ?? 0, s));
  }
  return sortie;
}

/** « Comparer deux dates » : ce qui est apparu entre `a` et `b`, et ce qui s'est éteint (plus d'activité
 *  depuis 7 jours à `b` alors qu'il brillait à `a`). Deux lectures de `agesAu`, aucune donnée nouvelle. */
export function diffAu(noeuds: KnowledgeNode[], activite: Map<string, number>, a: number, b: number) {
  const [t1, t2] = a <= b ? [a, b] : [b, a];
  const avant = agesAu(noeuds, activite, t1), apres = agesAu(noeuds, activite, t2);
  const apparus: string[] = [], eteints: string[] = [];
  for (const [id, age2] of apres) {
    if (!avant.has(id)) { apparus.push(id); continue; }
    const age1 = avant.get(id);
    if (age1 != null && age1 < 168 && age2 != null && age2 >= 168) eteints.push(id);
  }
  return { apparus, eteints };
}

/** « Retiens que… » : la barre de commande crée un souvenir (origine humaine). Rend le texte à retenir, ou `null`. */
export function retiensQue(phrase: string): string | null {
  const t = /^\s*retiens\s+(?:que|qu['’])\s*([\s\S]+)$/i.exec(phrase)?.[1]?.trim();
  return t || null;
}

/** Une note de coffre (`obsidian:<coffre>:<chemin>`) : le coffre et son chemin relatif, ou `null`. */
export function noteDeCoffre(idNoeud: string): { coffre: string; chemin: string } | null {
  const m = /^obsidian:([^:]+):(.+)$/.exec(idNoeud);
  return m ? { coffre: m[1]!, chemin: m[2]! } : null;
}
