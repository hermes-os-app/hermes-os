import type { BlocDTO, PlanTableauDTO, TableauDTO } from "@/services/api/studio";
import { ajouterBloc, decouper, filmDe, genreDe, modifierBloc, OUTILS } from "./tableau";

/**
 * Le parcours « Nouveau Short » (propositions 41 et 43) : neuf étapes, dans l'ordre où un Short se fabrique, avec un arrêt à
 * chacune. Le parcours ne rend rien et ne coche rien seul : il lit où en est le projet et attend l'accord de l'opérateur.
 */
export type EtapeShort = "texte" | "voix" | "personnages" | "cles" | "accroche" | "videos" | "raccords" | "montage" | "publication";

export interface EtatEtape { id: EtapeShort; titre: string; pret: boolean; valide: boolean; ou: string }

const TITRES: Record<EtapeShort, string> = {
  texte: "Texte", voix: "Voix", personnages: "Personnages", cles: "Images clés", accroche: "Accroche", videos: "Vidéos",
  raccords: "Raccords", montage: "Montage", publication: "Publication",
};
export const ETAPES = Object.keys(TITRES) as EtapeShort[];

/** Au-dessous, un Short ne se monétise pas ; au-dessus, ce n'en est plus un. */
export const SHORT_S = { mini: 61, maxi: 180 };
/** Débit d'une voix posée : 2,5 mots par seconde. Une estimation, la voix enregistrée dit le vrai. */
export const dureeDite = (texte: string) => Math.round(texte.split(/\s+/).filter((m) => /[\p{L}\p{N}]/u.test(m)).length / 2.5);

export const plansGardes = (t: TableauDTO) => t.plans.filter((p) => !p.ecarte);
export const texteDuShort = (t: TableauDTO) => plansGardes(t).map((p) => p.texte ?? "").filter(Boolean).join(" ");

const rendu = (t: TableauDTO, plan: string, genre: "image" | "video"): BlocDTO | undefined =>
  t.blocs.filter((b) => b.plan === plan && b.choisi && genreDe(b.choisi) === genre).slice(-1)[0];

/** L'ouverture et ses rivales. `sur` : le plan qu'elles remplacent. */
export function ouvertures(t: TableauDTO): PlanTableauDTO[] {
  const tete = t.plans.find((p) => !p.variante_de);
  return tete ? [tete, ...t.plans.filter((p) => p.variante_de === tete.id)] : [];
}

export function etapes(t: TableauDTO, verdicts: Record<string, string> = {}): EtatEtape[] {
  const plans = plansGardes(t);
  const film = filmDe(t);
  const images = plans.filter((p) => rendu(t, p.id, "image")).length;
  const persos = t.bibliotheque.filter((e) => e.genre === "personnage");
  const juges = film.filter((f) => ["ok", "reserve"].includes(verdicts[f.chemin] ?? "")).length;
  const secondes = dureeDite(texteDuShort(t));
  const voix = t.montage?.repliques.length ?? 0;
  const rivales = ouvertures(t).length;
  const ou: Record<EtapeShort, [boolean, string]> = {
    texte: [plans.some((p) => p.texte), secondes < SHORT_S.mini ? `Environ ${secondes} s à l'oral : il en faut plus de ${SHORT_S.mini} pour être monétisé.`
      : secondes > SHORT_S.maxi ? `Environ ${secondes} s à l'oral : un Short s'arrête à ${SHORT_S.maxi} s.` : `Environ ${secondes} s à l'oral, ${plans.length} plans.`],
    voix: [voix > 0 || !!t.montage?.voix, voix ? `${voix} répliques enregistrées.` : "Chaque plan durera ce que dure sa phrase."],
    personnages: [persos.length > 0 && persos.every((e) => e.choisi), persos.length ? `${persos.filter((e) => e.choisi).length} planches choisies sur ${persos.length}.`
      : "Une planche par personnage, avant toute image."],
    cles: [plans.length > 0 && images === plans.length, `${images} images clés sur ${plans.length}.`],
    accroche: [rivales > 0, rivales > 1 ? `${rivales} ouvertures à comparer.` : "Écris-en une seconde, rends les deux, garde celle qui t'arrête."],
    videos: [plans.length > 0 && film.length === plans.length, `${film.length} plans tournés sur ${plans.length}.`],
    raccords: [film.length > 0 && juges === film.length, `${juges} plans gardés par toi sur ${film.length}.`],
    montage: [t.versions.length > 0, t.versions.length ? "Le film est exporté." : "Assembler, écouter, exporter."],
    publication: [t.versions.length > 0, "Titre, légende, couverture. La mise en ligne reste ton geste."],
  };
  const valides = t.parcours?.valides ?? [];
  return ETAPES.map((id) => ({ id, titre: TITRES[id], pret: ou[id][0], ou: ou[id][1], valide: valides.includes(id) }));
}

export const etapeCourante = (e: EtatEtape[]) => e.find((x) => !x.valide) ?? null;

export const nouveauShort = (t: TableauDTO, texte: string): TableauDTO => ({ ...decouper(t, texte), parcours: { valides: [] } });

/** Revenir sur une étape rouvre aussi celles qui en dépendent. */
export function valider(t: TableauDTO, id: EtapeShort, oui: boolean): TableauDTO {
  const avant = t.parcours?.valides ?? [];
  return { ...t, parcours: { valides: oui ? [...new Set([...avant, id])] : avant.filter((x) => ETAPES.indexOf(x as EtapeShort) < ETAPES.indexOf(id)) } };
}

/** Une rivale entre écartée du film : tant que rien n'est choisi, le montage ne joue pas deux ouvertures de suite. */
export function ajouterOuverture(t: TableauDTO, texte: string): TableauDTO {
  const tete = ouvertures(t)[0];
  if (!tete || !texte.trim()) return t;
  let n = t.plans.length + 1;
  while (t.plans.some((p) => p.id === `plan_${n}`)) n += 1;
  const plan: PlanTableauDTO = { id: `plan_${n}`, nom: `Accroche ${"BCDEFGH"[ouvertures(t).length - 1] ?? "+"}`, texte: texte.trim(), variante_de: tete.id, ecarte: true };
  const ou = t.plans.indexOf(tete) + ouvertures(t).length;
  const [fini, bloc] = ajouterBloc({ ...t, plans: [...t.plans.slice(0, ou), plan, ...t.plans.slice(ou)] }, OUTILS.find((o) => o.id === "cle")!, undefined, plan.id);
  return modifierBloc(fini, bloc.id, { fiche: { ...bloc.fiche, consigne: plan.texte! } });
}

export function choisirOuverture(t: TableauDTO, id: string): TableauDTO {
  const rivales = ouvertures(t).map((p) => p.id);
  return rivales.includes(id) ? { ...t, plans: t.plans.map((p) => (rivales.includes(p.id) ? { ...p, ecarte: p.id !== id } : p)) } : t;
}

/** Le rendu le plus abouti d'une ouverture, pour la comparer : sa vidéo, sinon son image. */
export const renduDe = (t: TableauDTO, plan: string) => (rendu(t, plan, "video") ?? rendu(t, plan, "image"))?.choisi ?? "";
