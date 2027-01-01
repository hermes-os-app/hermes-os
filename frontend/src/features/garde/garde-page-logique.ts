/** Dérivations de la Garde en une page (2026-11-15). Pures (sauf les deux réécritures d'URL du tiroir, en fin de fichier), testées (garde-page-logique.test.ts).
 *  Elles ne font que classer ce que les routes servent déjà : aucune n'invente une donnée. */
import { urlPourVue } from "@/hooks/use-url-vue";
import type { ApprobationAegis } from "@/types/hermes";
import type { CategorieAegis } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { NIVEAUX, classerDecision, historique, passeSeule } from "./garde-logique";
import { nomNiveau } from "./garde-noms";

// ── Simulateur : rejouer les décisions passées contre chaque niveau ──────────

export interface Rejeu { niveau: string; seules: number; demandees: number; humaines: number; inconnues: number; total: number }

/** Chaque décision de l'historique fut une demande. À un niveau donné, elle serait passée seule si sa
 *  catégorie y passe seule (même comparaison qu'Aegis, `passeSeule`), resterait humaine si la catégorie
 *  est à validation obligatoire (§17.3), sinon serait encore demandée. Une catégorie absente de la
 *  matrice servie est comptée à part, jamais devinée. */
export function rejouer(liste: ApprobationAegis[] | undefined, categories: CategorieAegis[] | undefined): Rejeu[] {
  const h = historique(liste);
  const par = new Map((categories ?? []).map((c) => [c.nom, c]));
  return NIVEAUX.map((niveau) => {
    let seules = 0, demandees = 0, humaines = 0, inconnues = 0;
    for (const a of h) {
      const c = par.get(a.action_type);
      if (!c) inconnues++;
      else if (c.mandatory_validation) humaines++;
      else if (passeSeule(c, niveau)) seules++;
      else demandees++;
    }
    return { niveau, seules, demandees, humaines, inconnues, total: h.length };
  });
}

// ── Règle apprise : la même demande tranchée pareil, plusieurs fois ─────────

export interface RegleApprise { categorie: string; cible: string; agent: string; decision: "refus" | "accord"; fois: number }

const cibleBrute = (a: ApprobationAegis) => (a.target_path || a.description || "").trim();

/** Une suggestion naît de `seuil` décisions identiques (même catégorie, même cible, même agent) toutes
 *  dans le même sens. Une seule décision contraire l'annule : l'opérateur hésite, la Garde ne propose rien. */
export function reglesApprises(liste: ApprobationAegis[] | undefined, seuil = 3): RegleApprise[] {
  const groupes = new Map<string, { r: RegleApprise; contraire: boolean }>();
  for (const a of historique(liste)) {
    const cl = classerDecision(a);
    if (cl !== "accordee" && cl !== "refusee") continue;
    const decision = cl === "refusee" ? "refus" : "accord";
    const cle = `${a.action_type}\u0000${cibleBrute(a)}\u0000${a.requesting_agent}`;
    const g = groupes.get(cle);
    if (!g) groupes.set(cle, { r: { categorie: a.action_type, cible: cibleBrute(a), agent: a.requesting_agent, decision, fois: 1 }, contraire: false });
    else if (g.r.decision !== decision) g.contraire = true;
    else g.r.fois++;
  }
  return [...groupes.values()].filter((g) => !g.contraire && g.r.fois >= seuil).map((g) => g.r).sort((a, b) => b.fois - a.fois);
}

// ── Ronde de garde : des contrôles datés, chacun « non mesuré » s'il manque ──

export type Ton = "ok" | "a" | "r" | "g";
export interface Controle { nom: string; ton: Ton; valeur: string }

export interface EntreesRonde {
  maintenant: number;
  sauvegarde?: { a: number; ok: boolean } | null;
  sauvegardeLue: boolean;
  versionAJour?: boolean | null;
  arretUrgence?: boolean | null;
  porteesVivantes?: number | null;
  appareils?: number | null;
  derogation?: boolean | null;
  sousSystemesDefaillants?: number | null;
  servicesEnEchec?: number | null;
}

const jours = (ms: number) => Math.floor(ms / 86_400_000);

export function ronde(e: EntreesRonde): Controle[] {
  const nm = (nom: string): Controle => ({ nom, ton: "g", valeur: "non mesuré" });
  const out: Controle[] = [];
  if (!e.sauvegardeLue) out.push(nm("Sauvegarde de l'agent"));
  else if (!e.sauvegarde) out.push({ nom: "Sauvegarde de l'agent", ton: "r", valeur: "jamais" });
  else {
    const ms = e.sauvegarde.a < 1e12 ? e.sauvegarde.a * 1000 : e.sauvegarde.a, j = jours(e.maintenant - ms);
    out.push({ nom: "Sauvegarde de l'agent", ton: !e.sauvegarde.ok ? "r" : j > 7 ? "a" : "ok", valeur: !e.sauvegarde.ok ? "en échec" : j === 0 ? "aujourd'hui" : `il y a ${pluriel(j, "jour")}` });
  }
  out.push(e.versionAJour == null ? nm("Version de l'agent") : { nom: "Version de l'agent", ton: e.versionAJour ? "ok" : "a", valeur: e.versionAJour ? "à jour" : "mise à jour prête" });
  out.push(e.servicesEnEchec == null ? nm("Services") : { nom: "Services", ton: e.servicesEnEchec ? "r" : "ok", valeur: e.servicesEnEchec ? `${e.servicesEnEchec} en échec` : "aucun en échec" });
  out.push(e.sousSystemesDefaillants == null ? nm("Pièces internes") : { nom: "Pièces internes", ton: e.sousSystemesDefaillants ? "r" : "ok", valeur: e.sousSystemesDefaillants ? `${e.sousSystemesDefaillants} en panne` : "aucune en panne" });
  out.push(e.porteesVivantes == null ? nm("Dossiers ouverts à l'agent") : { nom: "Dossiers ouverts à l'agent", ton: e.porteesVivantes ? "a" : "ok", valeur: e.porteesVivantes ? String(e.porteesVivantes) : "aucun" });
  out.push(e.appareils == null ? nm("Téléphones appariés") : { nom: "Téléphones appariés", ton: "ok", valeur: String(e.appareils) });
  out.push(e.derogation == null ? nm("Autonomie élargie à la main") : { nom: "Autonomie élargie à la main", ton: e.derogation ? "a" : "ok", valeur: e.derogation ? "oui" : "non" });
  out.push(e.arretUrgence == null ? nm("Arrêt d'urgence") : { nom: "Arrêt d'urgence", ton: e.arretUrgence ? "r" : "ok", valeur: e.arretUrgence ? "engagé" : "non engagé" });
  return out;
}

export function bilanRonde(c: Controle[]): { mesures: number; bons: number; pire: Ton } {
  const mes = c.filter((x) => x.ton !== "g");
  const pire: Ton = mes.some((x) => x.ton === "r") ? "r" : mes.some((x) => x.ton === "a") ? "a" : mes.length ? "ok" : "g";
  return { mesures: mes.length, bons: mes.filter((x) => x.ton === "ok").length, pire };
}

// ── Phrase d'état ─────────────────────────────────────────────────────────

export function phraseEtat(p: { attente: number | null; niveau: string | null; derogation: boolean | null }): { tete: string; accent: string | null; queue: string } {
  const tete = p.attente == null ? "Lecture de la file d'Aegis…" : p.attente === 0 ? "Rien n'attend ta décision." : p.attente === 1 ? "1 demande attend ta décision." : `${p.attente} demandes attendent ta décision.`;
  if (!p.niveau) return { tete, accent: null, queue: "" };
  return { tete, accent: `Aegis est en mode ${nomNiveau(p.niveau).toLowerCase()}`, queue: p.derogation ? ", par ta dérogation." : "." };
}

/** Le tiroir vit en local (le store ne revient pas à `garde` à la fermeture : HOS-198, changer la vue remonte toute la
 *  page) ; l'URL, elle, doit dire ce qui est affiché. Sans cela, fermer le registre laissait `?vue=governance`, et un
 *  rechargement ou un lien copié rouvraient le tiroir (vérification du 2026-11-15). */
export function urlTiroirFerme(): void {
  window.history.replaceState(null, "", urlPourVue("garde", null));
}

/** Rouvrir le tiroir déjà nommé par le store ne change pas le store : sa synchronisation n'écrirait rien. */
export function urlTiroirOuvert(vue: string, onglet: string | null = null): void {
  const cible = urlPourVue(vue, onglet);
  if (cible !== `${window.location.pathname}${window.location.search}`) window.history.pushState(null, "", cible);
}
