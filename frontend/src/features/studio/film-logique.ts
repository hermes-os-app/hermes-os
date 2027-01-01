import type { BlocDTO, EntreeBibliothequeDTO, PlanTableauDTO, TableauDTO } from "@/services/api/studio";
import { pluriel } from "@/lib/noms";
import { filmDe, genreDe, genreDuBloc, type Colonne, type Etat } from "./tableau";

/**
 * Le film vu d'un seul coup d'œil : ce que montrent la bande des plans, la phrase du haut et les quatre étapes de l'établi
 * (maquette « Studio en nuée » validée le 2026-12-28). Tout ici est pur.
 */
export type IdEtape = "image" | "video" | "finition" | "film";
export const ETAPES: { id: IdEtape; nom: string; colonnes: Colonne[] }[] = [
  { id: "image", nom: "Image clé", colonnes: ["image"] },
  { id: "video", nom: "Vidéo", colonnes: ["video"] },
  { id: "finition", nom: "Finition", colonnes: ["suite", "finition"] },
  { id: "film", nom: "Dans le film", colonnes: [] },
];
export const etapeDuBloc = (b: Pick<BlocDTO, "colonne">): IdEtape => ETAPES.find((e) => e.colonnes.includes(b.colonne))!.id;
export const blocsDe = (t: TableauDTO, plan: string, etape: IdEtape) =>
  t.blocs.filter((b) => b.plan === plan && ETAPES.find((e) => e.id === etape)!.colonnes.includes(b.colonne));

export interface EtatDuPlan {
  plan: PlanTableauDTO; numero: number;
  /** Ce que la bande affiche : la vidéo retenue, sinon la dernière image. */
  apercu: string;
  /** La vidéo que le film jouera. */
  video: string;
  cours?: { bloc: BlocDTO; etat: Etat }; echec?: { bloc: BlocDTO; etat: Etat };
  monte: boolean;
}

/** Un plan est au montage quand le montage joue bien sa vidéo d'aujourd'hui, pas celle d'avant l'agrandissement. */
export function plansDuFilm(t: TableauDTO, etats: Record<string, Etat>): EtatDuPlan[] {
  const film = new Map(filmDe(t).map((f) => [f.plan.id, f.chemin]));
  return t.plans.map((plan, i) => {
    const miens = t.blocs.filter((b) => b.plan === plan.id);
    const video = film.get(plan.id) ?? "";
    const dans = (etat: Etat["etat"]) => { const bloc = miens.find((b) => etats[b.id]?.etat === etat); return bloc && { bloc, etat: etats[bloc.id] }; };
    return {
      plan, numero: i + 1, video, apercu: video || [...miens].reverse().find((b) => b.choisi && genreDe(b.choisi) !== "audio")?.choisi || "",
      cours: dans("cours"), echec: dans("echec"), monte: Boolean(video) && Boolean(t.montage?.plans.some((p) => p.chemin === video)),
    };
  });
}

/** La phrase du haut : d'abord ce qui bouge, puis ce qui bloque, puis ce qui manque, enfin où en est le film. */
export function phraseDuFilm(plans: EtatDuPlan[], attendent: number): { vif?: string; mal?: string; suite?: string } {
  const dedans = plans.filter((p) => !p.plan.ecarte);
  if (!dedans.length) return { suite: "Ce film n'a pas encore de plan." };
  const cours = dedans.find((p) => p.cours);
  if (cours) return { vif: `« ${cours.plan.nom} » se fabrique.`, suite: attendent ? `${pluriel(attendent, "rendu")} ${attendent > 1 ? "attendent" : "attend"} ensuite.` : undefined };
  const echec = dedans.find((p) => p.echec);
  if (echec) return { mal: `« ${echec.plan.nom} » n'a pas abouti.`, suite: echec.echec!.etat.raison };
  const prets = dedans.filter((p) => p.video).length, montes = dedans.filter((p) => p.monte).length;
  const compte = `${prets} ${prets > 1 ? "plans prêts" : "plan prêt"} sur ${dedans.length}.`;
  const vide = dedans.find((p) => !p.apercu);
  if (vide) return { suite: compte, vif: `Le plan ${vide.numero} attend son image clé.` };
  const sans = dedans.find((p) => !p.video);
  if (sans) return { suite: compte, vif: `Le plan ${sans.numero} attend sa vidéo.` };
  return { suite: compte, vif: montes === dedans.length ? "Tous sont au montage." : montes ? `${montes} ${montes > 1 ? "sont" : "est"} au montage.` : "Aucun n'est encore au montage." };
}

/** Les mots sous chaque étape : où elle en est, sans l'ouvrir. */
export function motDeLEtape(etape: IdEtape, p: EtatDuPlan, blocs: BlocDTO[], etats: Record<string, Etat>): { mot: string; fait: boolean } {
  if (etape === "film") return p.plan.ecarte ? { mot: "Hors du film", fait: false } : p.monte ? { mot: "Au montage", fait: true } : { mot: p.video ? "À ajouter" : "Attend la vidéo", fait: false };
  const actif = blocs.map((b) => etats[b.id]).find((e) => e && !["pret", "faire"].includes(e.etat));
  if (actif) return { mot: actif.libelle, fait: false };
  const rendus = blocs.filter((b) => b.choisi);
  if (rendus.length) return { mot: etape === "image" ? pluriel(rendus.reduce((n, b) => n + b.fichiers.length, 0), "image") : "Prête", fait: true };
  if (etape === "finition") return { mot: "Facultatif", fait: false };
  return { mot: etape === "video" && !p.apercu ? "Attend l'image" : "À faire", fait: false };
}

/** Les personnages, décors et accessoires qu'une étape du plan prend vraiment en référence. */
export function presents(t: TableauDTO, plan: string): EntreeBibliothequeDTO[] {
  const cites = new Set(t.blocs.filter((b) => b.plan === plan).flatMap((b) => Object.values(b.fiche.parametres).flat()).filter((x): x is string => typeof x === "string"));
  return t.bibliotheque.filter((e) => e.fichiers.some((f) => cites.has(f)));
}

/** Le bloc à montrer en ouvrant une étape : celui qui travaille, sinon le dernier rendu, sinon le dernier préparé. */
export const blocAOuvrir = (blocs: BlocDTO[], etats: Record<string, Etat>): BlocDTO | undefined =>
  blocs.find((b) => etats[b.id]?.etat === "cours") ?? blocs.filter((b) => b.choisi).at(-1) ?? blocs.at(-1);

/** L'étape où il reste quelque chose à faire. */
export function etapeUtile(t: TableauDTO, p: EtatDuPlan): IdEtape {
  const actif = p.cours ?? p.echec;
  if (actif) return etapeDuBloc(actif.bloc);
  return p.video || t.blocs.some((b) => b.plan === p.plan.id && b.choisi && genreDuBloc(b) === "image") ? "video" : "image";
}

/** « 3 min 32 », « 48 s ». */
export const dureeLue = (s: number) => (s >= 60 ? `${Math.floor(Math.round(s) / 60)} min ${String(Math.round(s) % 60).padStart(2, "0")}` : `${Math.round(s)} s`);
