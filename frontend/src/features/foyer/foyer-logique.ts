/** Foyer — dérivations pures (refonte Braise, 2026-10-23).
 *
 *  Le constat et le fil du jour sont des fonctions de ce que les routes ont
 *  rendu : aucune phrase n'affirme ce qu'aucune donnée ne porte, et une
 *  donnée absente se dit « non mesuré ». */

import type { ApprobationAegis } from "@/types/hermes";
import type { ExecutionSituation, SituationCockpit } from "@/types/cockpit";
import type { RoutinesDTO } from "@/services/client";

const JOUR_S = 86_400;

export const hhmm = (d: Date) => d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

export function dureeCourte(s: number): string {
  if (!Number.isFinite(s) || s < 0) return "non mesuré";
  if (s < 90) return `${Math.max(1, Math.round(s))} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  // Arrondir d'abord : arrondir les seules minutes rendait « 4 h 60 » (2026-12-28).
  const min = Math.round(s / 60);
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}

const memeJour = (a: Date, b: Date) => a.toDateString() === b.toDateString();

/** Un passage de routine est-il en train de tourner ? Le ticker le dit
 *  (`en_cours`) ; la durée n'est donnée que si le dernier passage porte un
 *  horodatage, sinon on ne la devine pas. */
export interface PassageEnCours { nom: string; depuis_s: number | null }

export function passageEnCours(r: RoutinesDTO | undefined, maintenantMs: number): PassageEnCours | null {
  if (!r?.ticker?.en_cours) return null;
  const nom = r.elements.find((e) => e.etat === "running" || e.etat === "en_cours")?.nom
    ?? r.elements.find((e) => e.genre === "briefing")?.nom
    ?? "Une routine";
  const a = r.ticker.dernier_passage;
  return { nom, depuis_s: typeof a === "number" ? Math.max(0, maintenantMs / 1000 - a) : null };
}

/** Résultats « terminés » que le disque contredit, des dernières 48 h. */
export function contredites(s: SituationCockpit | undefined, maintenantMs: number): ExecutionSituation[] {
  return (s?.travail.recentes ?? []).filter((x) => {
    if (x.qualite !== "contredite") return false;
    const t = x.fini_le ? Date.parse(x.fini_le) : NaN;
    return Number.isNaN(t) || maintenantMs - t < 2 * JOUR_S * 1000;
  });
}

export const enAttente = (a: ApprobationAegis[] | undefined) =>
  a ? a.filter((x) => x.status === "pending" && !x.expired) : null;

const NOMBRES = ["Aucun", "Un", "Deux", "Trois", "Quatre", "Cinq", "Six", "Sept", "Huit", "Neuf"];
export const nombreEnLettres = (n: number) => NOMBRES[n] ?? String(n);

export interface EntreesConstat {
  actives: ExecutionSituation[];
  passage: PassageEnCours | null;
  modele: string | null;
  nbContredites: number;
  nbAttente: number | null;
  nbPanne: number;
  nbInterrompues: number;
  /** Ce qui tient un modèle hors des missions : un banc, un rendu, une indexation. */
  travail?: { nom: string; modele: string; attend: boolean; depuis_s: number | null } | null;
  /** Le prochain rendez-vous d'aujourd'hui : dit seulement quand rien de plus pressé n'est à dire. */
  rendezVous?: { nom: string; heure: string } | null;
}

export type Fragment = { t: string; ton?: "vif" | "mal" };

/** Le constat, en fragments : `vif` prend la braise (le vivant), `mal` la
 *  couleur d'alarme (un défaut). Rien ne tourne et rien n'est en défaut :
 *  on le dit, c'est l'information. */
export function composerConstat(e: EntreesConstat): Fragment[] {
  const f: Fragment[] = [];
  const s = (n: number) => (n > 1 ? "s" : "");
  if (e.passage) {
    f.push({ t: `${e.passage.nom} tourne`, });
    if (e.passage.depuis_s !== null) f.push({ t: ` depuis ${dureeCourte(e.passage.depuis_s)}`, ton: "vif" });
    f.push({ t: e.modele ? ` sur ${e.modele}. ` : ". " });
  } else if (e.actives.length) {
    const n = e.actives.length;
    f.push({ t: `${nombreEnLettres(n)} exécution${s(n)} `, ton: "vif" });
    f.push({ t: `tourne${n > 1 ? "nt" : ""}${e.modele ? ` sur ${e.modele}` : ""}. ` });
  } else if (e.travail) {
    // « Rien ne tourne » s'affichait pendant un banc de plusieurs heures (2026-12-26) : seules les missions comptaient.
    f.push({ t: e.travail.nom, ton: "vif" });
    if (e.travail.attend) f.push({ t: ` : ${e.travail.modele} attend la carte. ` });
    else f.push({ t: ` : ${e.travail.modele} travaille${e.travail.depuis_s === null ? "" : ` depuis ${dureeCourte(e.travail.depuis_s)}`}. ` });
  } else {
    f.push({ t: "Rien ne tourne. " });
  }
  if (e.nbContredites) {
    f.push({ t: `${nombreEnLettres(e.nbContredites)} résultat${s(e.nbContredites)}`, ton: "mal" });
    f.push({ t: ` récent${s(e.nbContredites)} ${e.nbContredites > 1 ? "sont contredits" : "est contredit"} par le disque. ` });
  }
  if (e.nbPanne) {
    f.push({ t: `${nombreEnLettres(e.nbPanne)} service${s(e.nbPanne)} en panne. `, ton: "mal" });
  }
  if (e.nbAttente) {
    f.push({ t: `${(e.nbAttente === 1 ? "Une" : nombreEnLettres(e.nbAttente))} décision${s(e.nbAttente)} t'attend${e.nbAttente > 1 ? "ent" : ""}. `, ton: "vif" });
  }
  if (!e.nbContredites && !e.nbPanne && !e.nbAttente) {
    if (!e.nbInterrompues && e.rendezVous) f.push({ t: `${e.rendezVous.nom} à ${e.rendezVous.heure}.`, ton: "vif" });
    else f.push({ t: e.nbInterrompues ? `${nombreEnLettres(e.nbInterrompues)} exécution${s(e.nbInterrompues)} interrompue${s(e.nbInterrompues)}. ` : "Aucun défaut mesuré." });
  }
  return f;
}

// ── Journée ─────────────────────────────────────────────────────────

/** Le même incident répété n'en est qu'un : treize refus de la carte remplissaient la frise et cachaient le reste. */
export function regrouperIncidents(incidents: { quand: string; texte: string }[]): { quand: string; texte: string; fois: number }[] {
  const par = new Map<string, { quand: string; texte: string; fois: number }>();
  for (const i of incidents) {
    const deja = par.get(i.texte);
    if (!deja) par.set(i.texte, { ...i, fois: 1 });
    else { deja.fois += 1; if (Date.parse(i.quand) > Date.parse(deja.quand)) deja.quand = i.quand; }
  }
  return [...par.values()];
}

/** « Briefing de 08:39 », et le jour dès qu'il n'est plus celui d'aujourd'hui : ses « ce soir » ne valent plus. */
export function titreBriefing(a: number, maintenant: Date): { titre: string; ancien: boolean } {
  const d = new Date(a * 1000);
  if (memeJour(d, maintenant)) return { titre: `Briefing de ${hhmm(d)}`, ancien: false };
  const hier = memeJour(d, new Date(maintenant.getTime() - JOUR_S * 1000));
  return { titre: hier ? `Briefing d'hier, ${hhmm(d)}` : `Briefing du ${d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}`, ancien: true };
}
