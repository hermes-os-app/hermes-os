/** Ta journée (refonte en nuée, 2026-12-28) : les moments d'une journée, de minuit à demain 6 h.
 *
 *  Remplace le fil du jour, dont les étiquettes portaient des identifiants (« cockpit:c70e… ») et débordaient à gauche.
 *  Chaque moment vient d'une route : un rendez-vous, un banc, un briefing, un accord. Rien n'est inventé pour remplir. */
import type { ApprobationAegis } from "@/types/hermes";
import type { SituationCockpit } from "@/types/cockpit";
import type { BancPasseDTO, BriefingDTO, JourDTO, QuotidienDTO, RoutinesDTO } from "@/services/client";
import { nomModele, pluriel } from "@/lib/noms";
import { contredites, dureeCourte, hhmm, regrouperIncidents, titreBriefing } from "./foyer-logique";

/** Fin de la scène, en heures depuis minuit : le briefing du lendemain y tient. */
export const FIN = 30;

export interface Moment {
  cle: string;
  /** Heures depuis minuit ; 24 et plus = demain. */
  a: number;
  fin?: number;
  nom: string;
  heure: string;
  quand: string;
  titre: string;
  detail: string;
  ton?: "mal";
  genre?: "briefing";
  /** Le texte vient de quelqu'un (agenda, rappel) : l'interface dans une autre langue ne le traduit pas. */
  ecrit?: boolean;
  lien?: { libelle: string; vue: string; param?: string | null };
}

export interface EntreesJournee {
  maintenant: Date;
  routines?: RoutinesDTO;
  briefing?: BriefingDTO["briefing"];
  approbations?: ApprobationAegis[];
  situation?: SituationCockpit;
  incidents?: { quand: string; texte: string }[];
  jours?: JourDTO[];
  rappels?: QuotidienDTO["rappels"];
  bancs?: BancPasseDTO[];
  travail?: { nom: string; modele: string; depuis: number | null; vue: string } | null;
}

/** Deux mesures ou deux accords séparés de moins d'une heure se lisent comme un seul moment. */
const VOISIN = 1;

function grouper<T extends { a: number; z: number }>(l: T[]): T[][] {
  const lots: T[][] = [];
  for (const x of [...l].sort((p, q) => p.a - q.a)) {
    const dernier = lots[lots.length - 1];
    if (dernier && x.a - Math.max(...dernier.map((y) => y.z)) < VOISIN) dernier.push(x); else lots.push([x]);
  }
  return lots;
}

export function composerJournee(e: EntreesJournee): Moment[] {
  const minuit = new Date(e.maintenant); minuit.setHours(0, 0, 0, 0);
  const demain = new Date(minuit); demain.setDate(demain.getDate() + 1);
  const heures = (d: Date | number) => ((typeof d === "number" ? d * 1000 : d.getTime()) - minuit.getTime()) / 3_600_000;
  const lisible = (h: number) => hhmm(new Date(minuit.getTime() + h * 3_600_000));
  const dans = (h: number) => Number.isFinite(h) && h >= 0 && h < FIN;
  const jourDe = (h: number) => (h < 24 ? "Aujourd'hui" : "Demain");
  const now = heures(e.maintenant);
  const m: Moment[] = [];

  const b = e.briefing ? heures(e.briefing.a) : null;
  if (e.briefing && b !== null && dans(b)) {
    m.push({ cle: "briefing", a: b, nom: "Briefing", heure: lisible(b), quand: `${e.briefing.erreur ? "En échec" : "Livré"} à ${lisible(b)}`, titre: titreBriefing(e.briefing.a, e.maintenant).titre,
      detail: e.briefing.erreur ?? "", genre: "briefing", ton: e.briefing.erreur ? "mal" : undefined });
  }
  for (const p of e.routines?.ticker?.passages ?? []) {
    const h = heures(p.a);
    // Le passage qui a livré le briefing est le briefing : deux étiquettes à la même minute se recouvraient.
    if (!dans(h) || (b !== null && Math.abs(h - b) < 0.5) || p.statut === "passee") continue;
    const reporte = p.statut === "reportee";
    m.push({ cle: `passage:${p.a}`, a: h, nom: reporte ? "Routine reportée" : "Routine en échec", heure: lisible(h), quand: `À ${lisible(h)}`,
      titre: reporte ? "Une routine a attendu" : "Une routine a échoué", detail: p.raison ?? "", ton: reporte ? undefined : "mal", lien: { libelle: "Régler les routines", vue: "cerveau" } });
  }
  const decides = (e.approbations ?? []).filter((a) => a.status !== "pending" && !Number.isNaN(Date.parse(a.created_at)))
    .map((a) => ({ a: heures(new Date(a.created_at)), z: heures(new Date(a.created_at)), refuse: a.status === "refused", quoi: a.description })).filter((x) => dans(x.a));
  for (const lot of grouper(decides)) {
    const refus = lot.filter((x) => x.refuse).length;
    m.push({ cle: `accords:${lot[0].a}`, a: lot[0].a, nom: pluriel(lot.length, "accord"), heure: lisible(lot[0].a),
      quand: lot.length > 1 ? `De ${lisible(lot[0].a)} à ${lisible(lot[lot.length - 1].a)}` : `À ${lisible(lot[0].a)}`,
      titre: lot.length > 1 ? `${lot.length} demandes tranchées` : "Une demande tranchée",
      detail: `${refus ? `${pluriel(refus, "refusée")}, ${pluriel(lot.length - refus, "acceptée")}. ` : ""}${lot.slice(0, 2).map((x) => x.quoi.slice(0, 90)).join(" ; ")}`,
      lien: { libelle: "Voir le registre", vue: "governance" } });
  }
  for (const x of contredites(e.situation, e.maintenant.getTime())) {
    const h = x.fini_le ? heures(new Date(x.fini_le)) : NaN;
    if (dans(h)) m.push({ cle: `contredite:${x.id}`, a: h, nom: "À relire", heure: lisible(h), quand: `À ${lisible(h)}`, titre: "Un résultat contredit par le disque",
      detail: x.titre.slice(0, 120), ton: "mal", lien: { libelle: "Relire", vue: "execution" } });
  }
  for (const i of regrouperIncidents(e.incidents ?? [])) {
    const h = heures(new Date(i.quand));
    if (dans(h)) m.push({ cle: `incident:${i.texte}`, a: h, nom: i.fois > 1 ? `Incident, ${i.fois} fois` : "Incident", heure: lisible(h), quand: `À ${lisible(h)}`,
      titre: "Un incident", detail: i.texte, ton: "mal", lien: { libelle: "Voir le flux", vue: "system", param: "evenements" } });
  }
  const mesures = (e.bancs ?? []).filter((p) => p.commence_le && p.statut !== "en_attente").map((p) => ({
    a: Math.max(0, heures(p.commence_le!)), z: p.fini_le ? heures(p.fini_le) : now, p })).filter((x) => dans(x.a) && x.z > 0);
  for (const lot of grouper(mesures)) {
    const modeles = [...new Set(lot.flatMap((x) => x.p.modeles))], fin = Math.max(...lot.map((x) => x.z)), enCours = lot.some((x) => x.p.statut === "en_cours");
    m.push({ cle: `bancs:${lot[0].p.id}`, a: lot[0].a, fin, nom: `${pluriel(modeles.length, "modèle")} au banc`, heure: lisible(lot[0].a),
      quand: enCours ? `Depuis ${lisible(lot[0].a)}` : `De ${lisible(lot[0].a)} à ${lisible(fin)}`, titre: enCours ? "Un banc est en cours" : `${pluriel(modeles.length, "modèle mesuré", "modèles mesurés")}`,
      detail: `${modeles.map(nomModele).join(", ")}.`, lien: { libelle: "Voir les notes", vue: "bancs" } });
  }
  const nuit = (e.bancs ?? []).filter((p) => p.statut === "en_attente" && p.options.des);
  if (nuit.length) {
    const a = Math.min(...nuit.map((p) => heures(p.options.des!))), fin = Math.max(...nuit.map((p) => heures(p.options.jusqu_a ?? p.options.des!)));
    const modeles = [...new Set(nuit.flatMap((p) => p.modeles))].map(nomModele);
    if (dans(a) && a > now) m.push({ cle: "nuit", a, fin: Math.min(FIN, fin), nom: "Bancs de nuit", heure: lisible(a), quand: `${a >= 24 ? "Cette nuit" : "Aujourd'hui"}, de ${lisible(a)} à ${lisible(fin)}`,
      titre: modeles.length > 1 ? `${modeles.length} modèles à mesurer` : `Banc de ${modeles[0]}`, detail: `${modeles.length > 1 ? `${modeles.join(", ")}. ` : ""}Laisse le PC allumé.`, lien: { libelle: "Changer", vue: "bancs" } });
  }
  for (const j of e.jours ?? []) for (const v of j.evenements) {
    const h = heures(v.debut);
    if (v.entier || !dans(h)) continue;
    m.push({ cle: `rdv:${v.id}`, a: h, ecrit: true, nom: v.titre, heure: lisible(h), quand: `${jourDe(h)} à ${lisible(h)}`, titre: v.titre, detail: v.agenda ? `Dans l'agenda ${v.agenda}.` : "", lien: { libelle: "Ouvrir le Quotidien", vue: "quotidien" } });
  }
  for (const r of e.rappels ?? []) {
    const h = heures(r.echeance);
    if (dans(h)) m.push({ cle: `rappel:${r.id}`, a: h, ecrit: true, nom: r.texte, heure: lisible(h), quand: `Rappel, ${jourDe(h).toLowerCase()} à ${lisible(h)}`, titre: r.texte, detail: "", lien: { libelle: "Ouvrir le Quotidien", vue: "quotidien" } });
  }
  for (const r of e.routines?.elements ?? []) {
    if (!r.active || !r.prochain) continue;
    const h = heures(new Date(r.prochain));
    if (dans(h) && h > now) m.push({ cle: `suite:${r.id}`, a: h, nom: r.genre === "briefing" ? "Briefing" : r.nom, heure: lisible(h), quand: `${jourDe(h)} à ${lisible(h)}`,
      titre: r.genre === "briefing" ? "Prochain briefing" : r.nom, detail: r.genre === "briefing" ? "Livré dans Telegram, en texte et en voix." : "", lien: { libelle: "Régler les routines", vue: "cerveau" } });
  }
  const t = e.travail;
  // Un banc est déjà dans la liste des mesures ; le reste (rendu, indexation, mission) ne laisse que son bail.
  if (t?.depuis && t.vue !== "models") {
    const a = Math.max(0, heures(t.depuis));
    if (dans(a) && now - a > 0.25) m.push({ cle: "travail", a, fin: now, nom: t.nom, heure: lisible(a), quand: `Depuis ${dureeCourte((now - a) * 3600)}`, titre: t.nom, detail: `${nomModele(t.modele)} y travaille.`, lien: { libelle: "Suivre", vue: t.vue } });
  }
  return m.sort((p, q) => p.a - q.a);
}

/** Ce qui occupe toute la journée n'a pas d'heure : il se dit en une phrase, il ne se place pas dans le courant. */
export function touteLaJournee(jours: JourDTO[] | undefined, maintenant: Date): string[] {
  const d = `${maintenant.getFullYear()}-${String(maintenant.getMonth() + 1).padStart(2, "0")}-${String(maintenant.getDate()).padStart(2, "0")}`;
  const j = jours?.find((x) => x.date === d);
  return j ? [...j.anniversaires.map((n) => `Anniversaire de ${n}`), ...j.evenements.filter((x) => x.entier).map((x) => x.titre)] : [];
}

/** Les rangées d'étiquettes, au-dessus et au-dessous du courant (pixels). La deuxième de chaque côté sert aux heures chargées. */
export const RANGEES = [62, 236, 106, 280] as const;
export interface Place { m: Moment; x: number; y: number | null }

/** Chaque étiquette prend la première rangée libre ; près de l'heure qu'il est, les rangées du milieu sont à l'essaim. Une
 *  étiquette sans place n'est pas dessinée sur une autre : elle se lit dans le panneau. */
export function placerEtiquettes(moments: Moment[], X: (h: number) => number, largeur: number, xMaintenant: number): Place[] {
  const occupe = RANGEES.map(() => [] as [number, number][]);
  return moments.map((m, i) => {
    const demi = Math.max(28, (Math.min(m.nom.length, 26) * 7.4 + 14) / 2);
    const x = Math.min(largeur - demi - 4, Math.max(demi + 4, X(m.fin === undefined ? m.a : (m.a + m.fin) / 2)));
    const ordre = i % 2 ? [1, 0, 3, 2] : [0, 1, 2, 3];
    const r = ordre.find((k) => (k < 2 || Math.abs(x - xMaintenant) > demi + 84)
      && occupe[k].every(([a, z]) => x + demi < a || x - demi > z));
    if (r === undefined) return { m, x, y: null };
    occupe[r].push([x - demi, x + demi]);
    return { m, x, y: RANGEES[r] };
  });
}
