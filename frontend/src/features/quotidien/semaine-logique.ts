import type { ArticleDTO, EnseigneDTO, JourDTO, Moment, PapierDTO, PlacardDTO, PrixDTO, QuotidienDTO, RepasDTO } from "@/services/client";
import { pluriel } from "@/lib/noms";

export const MOMENTS: { id: Moment; nom: string; heure: number }[] = [
  { id: "matin", nom: "Matin", heure: 8 }, { id: "midi", nom: "Midi", heure: 12.5 }, { id: "gouter", nom: "Goûter", heure: 16.5 }, { id: "diner", nom: "Dîner", heure: 20 },
];

export const jourLocal = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const heureDe = (s: number) => new Date(s * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
export const heures = (d: Date) => d.getHours() + d.getMinutes() / 60;
export const euros = (n: number) => n.toLocaleString("fr-FR", { style: "currency", currency: "EUR" });
export const court = (iso: string, mois: "long" | "short" = "long") => new Date(`${iso}T12:00`).toLocaleDateString("fr-FR", { day: "numeric", month: mois });

/** Le jour montré à l'arrivée : aujourd'hui s'il est dans la semaine, sinon le lundi. */
export const jourInitial = (jours: JourDTO[], aujourdhui = jourLocal()) => (jours.some((j) => j.date === aujourdhui) ? aujourdhui : jours[0]?.date ?? "");

const passe = (j: string, m: Moment, maintenant: Date) => {
  const auj = jourLocal(maintenant);
  return j < auj || (j === auj && heures(maintenant) >= { matin: 10, midi: 14, gouter: 17, diner: 21 }[m]);
};
/** Les cases que « Remplir » toucherait : à venir et sans rien, comme `repas.cases_vides` du serveur. */
export const casesVides = (jours: JourDTO[], maintenant = new Date()) =>
  jours.flatMap((j) => MOMENTS.filter((m) => !j.moments[m.id] && !passe(j.date, m.id, maintenant)).map((m) => `${j.date}:${m.id}`));

export type Fragment = { t: string; vif?: boolean };
type Dit = { mails?: number; factures?: PapierDTO[] };

/** La phrase du haut dit l'état de l'onglet : ce qui reste à faire, jamais un titre qui répète le nom de la page. */
export function phraseAujourdhui(d: QuotidienDTO, maintenant = new Date()): Fragment[] {
  const j = d.jours.find((x) => x.date === jourLocal(maintenant));
  const nom = maintenant.toLocaleDateString("fr-FR", { weekday: "long" });
  const debut = { t: `${nom.charAt(0).toUpperCase()}${nom.slice(1)}. ` };
  if (!j) return [debut];
  const reste = j.evenements.filter((e) => e.entier || e.debut * 1000 > maintenant.getTime());
  const soir = j.moments.diner;
  const suite = [j.anniversaires.length ? `L'anniversaire de ${j.anniversaires.join(" et ")}` : "", reste.length ? pluriel(reste.length, "rendez-vous", "rendez-vous") : "",
  ].filter(Boolean);
  const diner = soir?.dehors ? "Tu ne manges pas chez toi ce soir." : soir ? `Ce soir, ${soir.plat.charAt(0).toLowerCase()}${soir.plat.slice(1)}.` : "Le dîner reste à choisir.";
  return [debut, { t: `${suite.length ? `${suite.join(", ")}. ` : ""}${diner}`, vif: true }];
}

export function phraseRepas(d: QuotidienDTO, maintenant = new Date()): Fragment[] {
  const n = casesVides(d.jours, maintenant).length, a = d.courses.rayons.flatMap((r) => r.articles).filter((x) => !x.fait).length;
  return [{ t: n ? `${pluriel(n, "repas", "repas")} à choisir. ` : "Le menu est complet. " }, { t: a ? `${pluriel(a, "article")} à acheter.` : "Rien à acheter.", vif: true }];
}

export function phraseAgenda(d: QuotidienDTO, maintenant = new Date()): Fragment[] {
  const tous = d.jours.flatMap((j) => j.evenements), s = maintenant.getTime() / 1000;
  const suivant = tous.filter((e) => !e.entier && e.debut > s).sort((a, b) => a.debut - b.debut)[0];
  return [{ t: tous.length ? `${pluriel(tous.length, "rendez-vous", "rendez-vous")} cette semaine. ` : "Aucun rendez-vous cette semaine. " },
    ...(suivant ? [{ t: `Le prochain : ${suivant.titre}, ${new Date(suivant.debut * 1000).toLocaleDateString("fr-FR", { weekday: "long" })} à ${heureDe(suivant.debut)}.`, vif: true }] : [])];
}

export function phrasePapiers({ mails = 0, factures = [] }: Dit, maintenant = new Date()): Fragment[] {
  const p = factures[0];
  if (!mails && !p) return [{ t: "Rien n'attend. " }, { t: "Ni réponse, ni facture.", vif: true }];
  const jours = p ? Math.round((new Date(`${p.echeance}T12:00`).getTime() - new Date(`${jourLocal(maintenant)}T12:00`).getTime()) / 86_400_000) : 0;
  return [{ t: mails ? `${pluriel(mails, "réponse")} à donner. ` : "Aucun mail n'attend. " },
    ...(p ? [{ t: `${p.nom} : ${jours < 0 ? "en retard" : jours === 0 ? "c'est aujourd'hui" : jours === 1 ? "c'est pour demain" : `dans ${jours} jours`}.`, vif: true }] : [])];
}

/** D'où vient un prix, en deux mots. « estimé » se voit : c'est le seul que personne n'a relevé. */
export function source(p: PrixDTO | null | undefined): string {
  if (!p) return "sans prix";
  const le = p.le ? ` du ${court(p.le, "short")}` : "";
  if (p.source === "ticket") return `ticket${le}`;
  if (p.source === "corrigé") return `vu par toi${p.le ? ` le ${court(p.le, "short")}` : ""}`;
  if (p.source === "moyenne") return "moyenne nationale";
  return p.source;
}
export const estReleve = (p: PrixDTO | null | undefined) => !!p && !["estimé", "autre enseigne", "moyenne"].includes(p.source);
export const nombreDArticles = (e: EnseigneDTO) => e.releves + e.estimes + e.sans_prix;

/** « à manger avant vendredi » presse ; une date lointaine se lit telle quelle. */
export function limiteDe(p: PlacardDTO, maintenant = new Date()): string {
  if (!p.limite) return p.quantite;
  const n = Math.round((new Date(`${p.limite}T12:00`).getTime() - new Date(`${jourLocal(maintenant)}T12:00`).getTime()) / 86_400_000);
  const dit = n < 0 ? "date dépassée" : n === 0 ? "à manger aujourd'hui" : n === 1 ? "à manger demain au plus tard"
    : p.vite ? `à manger avant ${new Date(`${p.limite}T12:00`).toLocaleDateString("fr-FR", { weekday: "long" })}` : `jusqu'au ${court(p.limite)}`;
  return [p.quantite, dit].filter(Boolean).join(", ");
}

/** Ce que coûte un repas : les prix de la liste quand l'article y est, sinon l'estimation du modèle. Rien d'inventé : `null` s'il n'y a aucun prix. */
export function coutDuRepas(r: RepasDTO, articles: ArticleDTO[], enseigne: string): number | null {
  const vus = articles.filter((a) => a.pour.some((p) => p.id === r.id)).map((a) => (a.prix[enseigne]?.prix ?? 0) / Math.max(1, a.pour.length)).filter((x) => x > 0);
  const total = vus.length ? vus.reduce((n, x) => n + x, 0) : (r.ingredients ?? []).reduce((n, i) => n + (i.prix ?? 0), 0);
  return total > 0 ? total : null;
}

/** Où poser chaque rendez-vous sur sa journée. Deux qui se chevauchent se décalent, au lieu de s'écrire l'un sur l'autre. */
export function placer(evenements: { id: string; debut: number }[], premiere: number, parHeure: number, haut = 54): Record<string, number> {
  const y: Record<string, number> = {};
  let bas = -Infinity;
  for (const e of [...evenements].sort((a, b) => a.debut - b.debut)) {
    y[e.id] = Math.max((heures(new Date(e.debut * 1000)) - premiere) * parHeure, bas);
    bas = y[e.id] + haut;
  }
  return y;
}

/** « Newsletter Darty (12) » : le nom et le nombre. */
export const expediteur = (t: string) => { const m = /^(.*) \((\d+)\)$/.exec(t); return { nom: m?.[1] ?? t, nombre: Number(m?.[2] ?? 0) }; };
