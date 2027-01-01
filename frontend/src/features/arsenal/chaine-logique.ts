/** Dérivations pures du nœud « La chaîne » (canevas Arsenal, maquette B validée le 2026-11-15) :
 *  carte → modèles (et les rôles qu'ils portent) → agents. Aucun lien n'est inventé : un agent n'est relié
 *  à un modèle que par son `preferred_model`, une proposition ne vient que de la qualification. */
import type { CarteMemoire, LigneModele } from "./modeles-logique";

export interface PropositionRole {
  role: string;
  enPlace: string | null;
  propose: string;
}

/** Les propositions qualifiées qui changeraient vraiment quelque chose, rangées par modèle proposé. */
export function propositionsParModele(
  propositions: readonly { role_config: string; en_place: string | null; proposition: string | null }[],
): Map<string, PropositionRole[]> {
  const parModele = new Map<string, PropositionRole[]>();
  for (const p of propositions) {
    if (!p.proposition || p.proposition === p.en_place) continue;
    parModele.set(p.proposition, [
      ...(parModele.get(p.proposition) ?? []),
      { role: p.role_config, enPlace: p.en_place, propose: p.proposition },
    ]);
  }
  return parModele;
}

/** Les agents rattachés à un modèle par leur modèle préféré déclaré ; les autres passent par le routage. */
export function agentsParModele<A extends { preferred_model?: string }>(agents: readonly A[]): {
  parModele: Map<string, A[]>; routes: A[];
} {
  const parModele = new Map<string, A[]>();
  const routes: A[] = [];
  for (const a of agents) {
    if (a.preferred_model) parModele.set(a.preferred_model, [...(parModele.get(a.preferred_model) ?? []), a]);
    else routes.push(a);
  }
  return { parModele, routes };
}

export type EtSi =
  | { genre: "resident" }
  | { genre: "inconnu"; raison: string }
  | { genre: "tient" | "deborde"; besoin: number; place: number };

/** « Et si je chargeais ce modèle ? » La place se lit sur la carte entière, avec l'occupation mesurée :
 *  une source qui ne mesure pas ne sert jamais à conclure qu'un modèle tient (CLAUDE.md, admission). */
export function etSi(ligne: Pick<LigneModele, "loaded" | "gio">, carte: CarteMemoire | null): EtSi {
  if (ligne.loaded) return { genre: "resident" };
  if (ligne.gio == null) return { genre: "inconnu", raison: "empreinte non mesurée" };
  if (!carte || carte.occupeGio == null) return { genre: "inconnu", raison: "occupation de la carte non mesurée" };
  const place = carte.totalGio - carte.occupeGio;
  return { genre: ligne.gio <= place ? "tient" : "deborde", besoin: ligne.gio, place };
}

/** Calque shadow : par modèle alternatif, combien d'essais à l'ombre et contre quels modèles de production.
 *  Rien n'est conclu ici (le shadow est expérimental) : on montre où il a regardé. */
export function shadowParModele(runs: readonly Record<string, unknown>[]): Map<string, { essais: number; termines: number; contre: string[] }> {
  const m = new Map<string, { essais: number; termines: number; contre: string[] }>();
  for (const r of runs) {
    const modele = typeof r.model === "string" ? r.model : null;
    if (!modele) continue;
    const e = m.get(modele) ?? { essais: 0, termines: 0, contre: [] };
    e.essais += 1;
    if (r.status === "completed") e.termines += 1;
    const prod = typeof r.production_model === "string" ? r.production_model : null;
    if (prod && !e.contre.includes(prod)) e.contre.push(prod);
    m.set(modele, e);
  }
  return m;
}

const JOUR_S = 86_400;

/** Curseur du temps : ce qui a réellement servi un jour donné, d'après le journal de décisions (`created_at` en
 *  secondes). `ilYa` = 0 pour aujourd'hui. L'historique des affectations de rôles n'est pas enregistré : on rejoue
 *  le modèle *exécuté*, pas le câblage. */
export function servisLeJour(
  decisions: readonly { created_at: number; model: string | null; outcome: null | { executed_model: string | null } }[],
  ilYa: number, maintenantS: number,
): Map<string, number> {
  const fin = Math.floor(maintenantS / JOUR_S) * JOUR_S + JOUR_S - ilYa * JOUR_S;
  const debut = fin - JOUR_S;
  const m = new Map<string, number>();
  for (const d of decisions) {
    if (d.created_at < debut || d.created_at >= fin) continue;
    const modele = d.outcome?.executed_model ?? d.model;
    if (modele) m.set(modele, (m.get(modele) ?? 0) + 1);
  }
  return m;
}

export type Commande =
  | { genre: "servir"; role: string; modele: string }
  | { genre: "retablir"; role: string }
  | { genre: "aller"; noeud: string }
  | { genre: "mesurer"; modele: string };

const sansAccent = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
function trouver(mot: string, choix: readonly string[]): string | null {
  const m = sansAccent(mot);
  if (!m) return null;
  return choix.find((c) => sansAccent(c) === m) ?? choix.find((c) => sansAccent(c).startsWith(m))
    ?? choix.find((c) => sansAccent(c).includes(m)) ?? null;
}

/** Palette « / » : quelques phrases courtes, jamais exécutées sans confirmation par l'appelant.
 *  « servir code avec gpt-oss », « rétablir code », « aller bancs », « mesurer mistral ». */
export function lirePalette(texte: string, ctx: { roles: readonly string[]; modeles: readonly string[]; noeuds: readonly string[] }): Commande | null {
  const t = sansAccent(texte);
  let r = /^servir\s+(\S+)\s+(?:avec|par|sur)\s+(.+)$/.exec(t);
  if (r) {
    const role = trouver(r[1], ctx.roles), modele = trouver(r[2], ctx.modeles);
    return role && modele ? { genre: "servir", role, modele } : null;
  }
  r = /^retablir\s+(.+)$/.exec(t);
  if (r) { const role = trouver(r[1], ctx.roles); return role ? { genre: "retablir", role } : null; }
  r = /^mesurer\s+(.+)$/.exec(t);
  if (r) { const modele = trouver(r[1], ctx.modeles); return modele ? { genre: "mesurer", modele } : null; }
  r = /^(?:aller(?:\s+a)?\s+)?(.+)$/.exec(t);
  const noeud = r ? trouver(r[1], ctx.noeuds) : null;
  return noeud ? { genre: "aller", noeud } : null;
}
