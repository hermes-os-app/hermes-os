import type { BancProfilDTO, BancVueDTO } from "@/services/client";
import { avisVersion } from "./banc-logique";
import type { LigneModele } from "./modeles-logique";

/** Où va chaque point de la nuée de l'Arsenal. Chaque modèle est un essaim, et les mêmes points se rangent de trois façons :
 *  par place prise, par vitesse, par compétence (maquette validée le 2026-12-28). Rien n'est dessiné sans mesure. */

export type VueNuee = "memoire" | "vitesses" | "forces";

export const AXES = ["outils", "code", "raisonnement", "relecture", "redaction", "contexte", "vision"] as const;
export type Axe = (typeof AXES)[number];
export const NOM_AXE: Record<Axe, string> = {
  outils: "Outils", code: "Code", raisonnement: "Raisonnement", relecture: "Relecture", redaction: "Rédaction", contexte: "Longs textes", vision: "Images",
};

export interface EssaimModele {
  tag: string; nom: string; gio: number | null; charge: boolean; processeur: boolean; actif: boolean;
  lecture: number | null; ecriture: number | null;
  notes: Partial<Record<Axe, number>>; vieux: boolean; avis?: string;
}

export function essaims(lignes: readonly LigneModele[], nom: (l: LigneModele) => string, profils: readonly BancProfilDTO[]): EssaimModele[] {
  const par = new Map(profils.map((p) => [p.modele, p]));
  const courts = nomsCourts(lignes.map(nom));
  return lignes.map((l, i) => {
    const p = par.get(l.tag);
    const notes: Partial<Record<Axe, number>> = {};
    for (const a of AXES) { const n = p?.competences[a]?.note; if (n != null) notes[a] = n; }
    return {
      tag: l.tag, nom: courts[i], gio: l.processeur ? null : l.gio, charge: l.loaded && !l.processeur, processeur: l.processeur, actif: l.roles.length > 0,
      lecture: l.modele?.vitesse?.lecture ?? null, ecriture: l.modele?.vitesse?.code ?? p?.vitesse ?? null, notes, vieux: !!p?.a_remesurer, avis: p ? avisVersion(p) : "",
    };
  });
}

/** Le nom court, sous un essaim : la taille et la fenêtre se lisent dans la fiche. La fenêtre ne revient que pour séparer deux jumeaux. */
export function nomsCourts(noms: readonly string[]): string[] {
  const base = noms.map((n) => n.split(" · ")[0].replace(/\s\d+([.,]\d+)?\sMd\b/g, "").replace(/\s(compact|Flash)\b/g, "").trim());
  return base.map((b, i) => (base.indexOf(b) === base.lastIndexOf(b) || !noms[i].includes(" · ") ? b : `${b} · ${noms[i].split(" · ")[1]}`));
}

/** Ce que l'écran dit de la carte quand Hermes n'y suit aucun modèle. Le 2026-12-28, un modèle resté chargé après un redémarrage
 *  s'affichait « Carte libre » à 14,5 Gio pris : la mesure tranche. Le bureau en tient jusqu'à 0,9 à lui seul, d'où le seuil. */
export const carteSansModele = (occupeGio: number | null | undefined): "libre" | "occupee" | "inconnue" =>
  occupeGio == null ? "inconnue" : occupeGio > 2 ? "occupee" : "libre";

/** Le modèle dessiné au centre : le plus gros de ceux qui sont chargés. */
export const auCentre = (m: readonly EssaimModele[]): string | null =>
  m.filter((x) => x.charge).sort((a, b) => (b.gio ?? 0) - (a.gio ?? 0))[0]?.tag ?? null;

export interface Place { x: number; y: number; r: number; cache?: boolean; x1?: number; lecture?: number; ecriture?: number }
export interface Plan { hauteur: number; etroit: boolean; places: Place[]; centre: { x: number; y: number; r: number } }

const TOUR = Math.PI * 2;
const max = (l: number[]) => Math.max(1, ...l);

export function placer(vue: VueNuee, m: readonly EssaimModele[], largeur: number, centre: string | null): Plan {
  const etroit = largeur < 620;
  const cache = (y: number): Place => ({ x: largeur / 2, y, r: 0, cache: true });
  if (vue === "memoire") {
    const autres = m.filter((x) => x.tag !== centre);
    const c = etroit ? { x: largeur / 2, y: 122, r: 50 } : { x: largeur / 2, y: 325, r: 52 };
    const taille = (g: number | null, k: number) => 9 + Math.sqrt(g ?? 0.3) * k;
    const places = m.map((x): Place => {
      if (x.tag === centre) return c;
      const i = autres.indexOf(x);
      if (etroit) return { x: largeur / 6 + (i % 3) * largeur / 3, y: 318 + Math.floor(i / 3) * 116, r: taille(x.gio, 5.4) };
      const a = -Math.PI / 2 + ((i + 0.5) * TOUR) / autres.length, d = autres.length > 11 ? 1 - 0.27 * (i % 2) : 1 - 0.09 * (i % 2);
      return { x: c.x + Math.cos(a) * largeur * 0.41 * d, y: c.y - 8 + Math.sin(a) * 268 * d, r: taille(x.gio, 6.6) };
    });
    return { hauteur: etroit ? 290 + Math.ceil(autres.length / 3) * 116 : 690, etroit, places, centre: c };
  }
  if (vue === "vitesses") {
    const rang = m.filter((x) => x.ecriture || x.lecture).sort((a, b) => (b.ecriture ?? 0) - (a.ecriture ?? 0));
    const h = etroit ? 66 : 42, x0 = etroit ? 14 : 212, l1 = (etroit ? largeur - 28 : largeur - x0) * 0.4;
    const x1 = x0 + l1 + (etroit ? 62 : 92), l2 = largeur - x1 - (etroit ? 52 : 80);
    const lm = max(rang.map((x) => x.lecture ?? 0)), em = max(rang.map((x) => x.ecriture ?? 0));
    const places = m.map((x): Place => {
      const i = rang.indexOf(x);
      return i < 0 ? cache(-60) : { x: x0, y: 42 + i * h + (etroit ? 38 : h / 2), r: 0, x1, lecture: x.lecture ? Math.max(6, (l1 * x.lecture) / lm) : 0,
        ecriture: x.ecriture ? Math.max(6, (l2 * x.ecriture) / em) : 0 };
    });
    return { hauteur: rang.length * h + 56, etroit, places, centre: { x: 0, y: 0, r: 0 } };
  }
  const notes = m.filter((x) => Object.keys(x.notes).length);
  const n = etroit ? 2 : Math.max(3, Math.floor(largeur / 205)), c = largeur / n, h = etroit ? 200 : 210;
  const places = m.map((x): Place => {
    const i = notes.indexOf(x);
    return i < 0 ? cache(-80) : { x: c * (i % n) + c / 2, y: Math.floor(i / n) * h + 90, r: Math.min(72, c / 2 - 18) };
  });
  return { hauteur: Math.max(120, Math.ceil(notes.length / n) * h + 16), etroit, places, centre: { x: 0, y: 0, r: 0 } };
}

/** Un point : ses tirages, et d'où il part quand la nuée se range autrement. */
export interface Grain { a: number; r: number; p: number; q: number; s: number; x: number; y: number; fx: number; fy: number }

export const nombreDeGrains = (x: Pick<EssaimModele, "gio">) => Math.round(90 + (x.gio ?? 0.5) * 30);

/** L'empreinte d'un modèle : une part par compétence mesurée. Une compétence non mesurée laisse un vide, jamais un zéro. */
export function empreinte(notes: EssaimModele["notes"], b: Grain, x: number, y: number, r: number, t: number): [number, number] {
  const n = AXES.length, depart = Math.floor(b.q * n);
  let i = -1;
  for (let d = 0; d < n && i < 0; d++) if (notes[AXES[(depart + d) % n]] != null) i = (depart + d) % n;
  if (i < 0) return [x, y];
  const angle = (k: number) => -Math.PI / 2 + (k * TOUR) / n;
  const j = (i + 1) % n, o = 1 + 0.025 * Math.sin(t * 1.4 + b.a), u = Math.sqrt(b.p) * r * o;
  const na = (notes[AXES[i]] ?? 0) / 8, nb = notes[AXES[j]];
  if (nb == null) {
    const d = angle(i) + (b.s - 0.5) * 0.62;
    return [x + Math.cos(d) * na * u, y + Math.sin(d) * na * u];
  }
  const v = b.s;
  return [x + u * ((1 - v) * Math.cos(angle(i)) * na + (v * Math.cos(angle(j)) * nb) / 8), y + u * ((1 - v) * Math.sin(angle(i)) * na + (v * Math.sin(angle(j)) * nb) / 8)];
}

export function cible(vue: VueNuee, x: EssaimModele, b: Grain, q: Place, t: number, plan: Plan, maxi: { lecture: number; ecriture: number }): [number, number] {
  if (vue === "forces" && !q.cache) return empreinte(x.notes, b, q.x, q.y, q.r, t);
  if (vue === "vitesses" && !q.cache) {
    // Les points avancent au rythme mesuré : un modèle deux fois plus rapide coule deux fois plus vite.
    const lit = !!x.lecture && (b.q < 0.5 || !x.ecriture);
    const v = lit ? (x.lecture ?? 0) / maxi.lecture : (x.ecriture ?? 0) / maxi.ecriture, l = (lit ? q.lecture : q.ecriture) ?? 0;
    const f = (b.p + (t * v * 66) / Math.max(l, 60)) % 1;
    return [(lit ? q.x : q.x1 ?? 0) + f * l, q.y + (b.s - 0.5) * (plan.etroit ? 11 : 15) * (1 - 0.35 * f)];
  }
  const a = b.a + t * (x.charge ? 0.42 : 0.1) * (1.3 - b.r);
  const l = q.r * (b.r * (0.82 + 0.18 * Math.sin(3 * b.a + b.q * 2 + t * 0.5)) + 0.03 * Math.sin(t * 1.7 + b.p * 9));
  return [q.x + Math.cos(a) * l * 1.12, q.y + Math.sin(a) * l * 0.92];
}

/** « 3 rôles ont mieux, 7 attendent une mesure. », ou rien quand tout est mesuré et bien servi. */
export function phraseDesRoles(v: Pick<BancVueDTO, "roles"> | undefined): string | null {
  if (!v) return null;
  const n = (e: string) => v.roles.filter((r) => r.conseil?.etat === e).length;
  const mieux = n("mieux"), attente = n("a_mesurer");
  const a = mieux ? `${mieux} ${mieux > 1 ? "rôles ont" : "rôle a"} mieux` : "", b = attente ? `${attente} ${attente > 1 ? "attendent" : "attend"} une mesure` : "";
  if (!a && !b) return "Chaque rôle a son meilleur modèle.";
  return a && b ? `${a}, ${b}.` : a ? `${a}.` : `${attente} ${attente > 1 ? "rôles attendent" : "rôle attend"} une mesure.`;
}
