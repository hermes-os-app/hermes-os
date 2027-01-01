import type { BruitagePose, CoupeDTO, MontageDTO, NarrationDTO, PlanMonteDTO, PropositionDTO, RepliqueMonteeDTO, RepliquePosee, TableauDTO } from "@/services/api/studio";
import { filmDe } from "./tableau";

/** Ce que l'écran de montage calcule ; l'assemblage réel reste au serveur (`montage.chronologie` pose les mêmes instants). */

export const SORTIES: { id: string; l: string; e?: [number, number] }[] = [
  { id: "source", l: "taille des plans" }, { id: "v1080", l: "1080×1920 vertical", e: [1080, 1920] }, { id: "h1080", l: "1920×1080 horizontal", e: [1920, 1080] },
  { id: "v2160", l: "2160×3840 vertical", e: [2160, 3840] }, { id: "h2160", l: "3840×2160 horizontal", e: [3840, 2160] },
];
export const PLAN_MINI_S = 0.5;

export const MONTAGE_VIDE: MontageDTO = {
  plans: [], repliques: [], bruitages: [], voix: "", ambiance: "",
  reglages: { sortie: "source", fps: "24", sous_titres: "non", son_des_plans: true, normaliser: true, volume_ambiance: 0.18, volume_plans: 0.35 },
};

const cent = (n: number) => Math.round(n * 100) / 100;
export const gardee = (p: PlanMonteDTO) => Math.max(0, (p.fin_s || p.duree_s) - p.debut_s);

/** Où commence chaque plan, et la durée du tout ; un fondu superpose deux plans, donc avance le suivant. */
export function positions(plans: PlanMonteDTO[]): { departs: number[]; total: number } {
  const departs: number[] = [];
  let t = 0;
  plans.forEach((p, i) => { departs.push(t); t += gardee(p) - (i < plans.length - 1 ? p.fondu_s : 0); });
  return { departs, total: Math.max(0, t) };
}

export const instantDe = (r: RepliqueMonteeDTO, plans: PlanMonteDTO[], departs: number[]) => {
  const i = plans.findIndex((p) => p.cle === r.plan);
  return (i < 0 ? 0 : departs[i]) + r.debut_s;
};

const cleLibre = (pris: string[]) => { let n = pris.length + 1; while (pris.includes(`m${n}`)) n += 1; return `m${n}`; };

/**
 * Le montage suit le film : un plan refait (agrandi, prolongé) y remplace l'ancien à sa place, un plan neuf arrive à
 * la fin, et ce qu'on a coupé ou placé à la main reste. Un plan retiré du film sort, un fichier retiré du montage n'y
 * revient pas seul. Les plans ajoutés depuis les rushes gardent leur place.
 */
export function suivreCanevas(m: MontageDTO, t: TableauDTO, gardes: string[], durees: Record<string, number>): MontageDTO {
  const plans = m.plans.filter((p) => !p.cle.startsWith("plan") || t.plans.some((x) => x.id === p.cle));
  const retires = (m.retires ?? []).filter((c) => !gardes.includes(c));
  const poser = (cle: string | null, nom: string, chemin: string) => {
    const duree = cent(durees[chemin] ?? 0);
    const i = plans.findIndex((p) => (cle ? p.cle === cle : p.chemin === chemin));
    if (i >= 0) {
      if (plans[i].chemin !== chemin) {
        // Même plan, autre fichier : la coupe se garde si elle tient encore dedans.
        const tient = duree && plans[i].fin_s <= duree + 0.05;
        plans[i] = { ...plans[i], nom, chemin, duree_s: duree, ...(tient ? {} : { debut_s: 0, fin_s: duree }) };
      } else if (plans[i].nom !== nom || (duree && !plans[i].duree_s)) {
        plans[i] = { ...plans[i], nom, ...(duree && !plans[i].duree_s ? { duree_s: duree, fin_s: duree } : {}) };
      }
    } else plans.push({ cle: cle ?? cleLibre(plans.map((p) => p.cle)), nom, chemin, duree_s: duree, debut_s: 0, fin_s: duree, fondu_s: 0 });
  };
  for (const { plan, chemin } of filmDe(t)) if (!retires.includes(chemin)) poser(plan.id, plan.nom, chemin);
  for (const g of gardes) if (/\.(mp4|webm|mov)$/i.test(g) && !plans.some((p) => p.chemin === g)) poser(null, g.split(/[\\/]/).pop()!.replace(/(-audio)?\.[^.]+$/, ""), g);
  return { ...m, plans, ...(m.retires ? { retires } : {}) };
}

export const retirer = (m: MontageDTO, cle: string): MontageDTO => {
  const chemin = m.plans.find((p) => p.cle === cle)?.chemin;
  return { ...m, plans: m.plans.filter((p) => p.cle !== cle), retires: [...new Set([...(m.retires ?? []), ...(chemin ? [chemin] : [])])] };
};

/** Une proposition appliquée : de nouvelles coupes et de nouveaux fondus, plan par plan. */
export const appliquer = (m: MontageDTO, p: Pick<PropositionDTO, "coupes" | "fondus">): MontageDTO => ({
  ...m, plans: m.plans.map((x, i) => ({ ...x, debut_s: p.coupes[i]?.debut_s ?? x.debut_s, fin_s: p.coupes[i]?.fin_s ?? x.fin_s, fondu_s: p.fondus[i] ?? 0 })),
});

/** Tirer un bord. Le plan ne sort jamais de son fichier et garde au moins une demi-seconde. */
export function tirer(p: PlanMonteDTO, bord: "debut" | "fin", delta: number): PlanMonteDTO {
  const fin = p.fin_s || p.duree_s;
  return bord === "fin" ? { ...p, fin_s: cent(Math.min(p.duree_s, Math.max(p.debut_s + PLAN_MINI_S, fin + delta))) }
    : { ...p, debut_s: cent(Math.max(0, Math.min(fin - PLAN_MINI_S, p.debut_s + delta))) };
}

/** Couper un plan en deux à l'instant du curseur. Les deux moitiés gardent le même fichier. */
export function couper(m: MontageDTO, instant: number): MontageDTO {
  const { departs } = positions(m.plans);
  const i = m.plans.findIndex((p, k) => instant > departs[k] + PLAN_MINI_S && instant < departs[k] + gardee(p) - PLAN_MINI_S);
  if (i < 0) return m;
  const p = m.plans[i], ici = cent(p.debut_s + instant - departs[i]);
  const suite = { ...p, cle: cleLibre(m.plans.map((x) => x.cle)), nom: `${p.nom} (suite)`, debut_s: ici };
  return { ...m, plans: [...m.plans.slice(0, i), { ...p, fin_s: ici, fondu_s: 0 }, suite, ...m.plans.slice(i + 1)] };
}

export function deplacer(m: MontageDTO, cle: string, vers: number): MontageDTO {
  const p = m.plans.find((x) => x.cle === cle);
  if (!p) return m;
  const reste = m.plans.filter((x) => x.cle !== cle);
  reste.splice(Math.max(0, Math.min(reste.length, vers)), 0, p);
  return { ...m, plans: reste };
}

/** Ce qui s'entend : la réplique sans ses consignes de jeu entre crochets. */
export const sansConsignes = (t: string) => t.replace(/\[[^\]]*\]/g, " ").replace(/\s+/g, " ").trim();

/** La voix off faite plan par plan : chaque réplique sous son plan, à une demi-seconde. */
export function poserNarration(m: MontageDTO, r: Pick<NarrationDTO, "segments">, lignes: { id: string; texte: string }[], plansConnus: string[]): MontageDTO {
  // Écrites à la main, elles n'ont pas de plan à elles : toutes posées à 0,5 s, elles parlaient l'une sur l'autre (2026-12-28).
  let suite = 0.5;
  const neuves: RepliqueMonteeDTO[] = r.segments.filter((s) => s.reussi && s.chemin).map((s) => {
    const plan = plansConnus.includes(s.id) ? s.id : "", debut_s = plan ? 0.5 : cent(suite);
    if (!plan) suite += s.duree_s + 0.4;
    return { id: s.id, chemin: s.chemin, duree_s: cent(s.duree_s), texte: sansConsignes(lignes.find((l) => l.id === s.id)?.texte ?? ""), plan, debut_s };
  });
  return { ...m, voix: "", repliques: [...m.repliques.filter((x) => !neuves.some((n) => n.id === x.id)), ...neuves] };
}

const coupesDe = (m: MontageDTO): CoupeDTO[] => m.plans.map((p) => ({ debut_s: p.debut_s, fin_s: p.fin_s || p.duree_s }));
const repliquesPosees = (m: MontageDTO): RepliquePosee[] => m.repliques.map((r) => {
  const i = m.plans.findIndex((p) => p.cle === r.plan);
  return { chemin: r.chemin, debut_s: r.debut_s, ...(i >= 0 ? { plan: i + 1 } : {}) };
});

/** Ce qui part à l'analyse : les mesures ne dépendent que de cela. */
export const pourAnalyse = (m: MontageDTO) => ({
  plans: m.plans.map((p) => p.chemin), noms: m.plans.map((p) => p.nom), coupes: coupesDe(m), fondus: m.plans.slice(0, -1).map((p) => p.fondu_s),
  repliques: repliquesPosees(m), voix: m.repliques.length ? "" : m.voix, musique: m.ambiance,
});

export function pourAssembler(m: MontageDTO, projet: string, echelle?: [number, number]) {
  const r = m.reglages, parle = m.repliques.length > 0 || Boolean(m.voix);
  const entier = m.plans.every((p) => p.debut_s === 0 && (!p.fin_s || Math.abs(p.fin_s - p.duree_s) < 0.02));
  const fondus = m.plans.slice(0, -1).map((p) => p.fondu_s);
  return {
    ...(projet ? { projet } : {}), fps: Number(r.fps), echelle: echelle ?? SORTIES.find((s) => s.id === r.sortie)?.e,
    son_des_plans: r.son_des_plans, normaliser: r.normaliser,
    ...(entier ? {} : { coupes: coupesDe(m) }), ...(fondus.some(Boolean) ? { fondus } : {}),
    ...(m.repliques.length ? { repliques: repliquesPosees(m) } : m.voix ? { narration: m.voix } : {}),
    ...(m.ambiance ? { ambiance: m.ambiance, volume_ambiance: r.volume_ambiance } : {}),
    ...(parle ? { volume_plans_sous_voix: r.volume_plans } : {}),
    ...(m.bruitages.length ? { bruitages: m.bruitages.map(({ chemin, debut_s, volume }): BruitagePose => ({ chemin, debut_s, volume })) } : {}),
    ...(r.sous_titres !== "non" && (parle || r.son_des_plans) ? { sous_titres: true, langue: r.sous_titres } : {}),
  };
}

/** Le constat sous la durée. Les plateformes acceptent trois minutes pour un Short et un Reel. */
export function formatDe(total: number, vertical: boolean): string {
  if (!total) return "rien à monter";
  if (!vertical) return "format horizontal";
  return total <= 180 ? "bon pour un Short, un Reel et TikTok" : "trop long pour un Short ou un Reel (3 min au plus)";
}

/** Ce que les consignes disent entendre : la section `overall_soundscape` d'une consigne H3, phrase par phrase. */
export function sonsDeLaConsigne(consigne: string): string[] {
  const m = /overall_soundscape:\s*([\s\S]*?)(?:\n\s*\n|\n[a-z_]+:|$)/.exec(consigne);
  return (m?.[1] ?? "").split(/[.;,]\s+|\n/).map((s) => s.replace(/[.…]+$/, "").trim()).filter((s) => s.length > 3 && !/^n\/a$/i.test(s)).slice(0, 4);
}
