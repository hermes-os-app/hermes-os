import { useCallback, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { studioClient, type GenreMedia, type RecetteDTO, type NomCarnet, type ParametreWorkflowDTO, type WorkflowDTO } from "@/services/api/studio";

/**
 * Ce qu'un nœud du Studio tient pendant qu'on prépare un plan, et ce qui part au serveur (2026-12-11).
 *
 * Seuls les réglages **changés** voyagent : un défaut revu dans le fichier du workflow s'applique donc aussi aux plans
 * déjà préparés et aux préréglages.
 */
export type Etape = "cle" | "brouillon" | "agrandir" | "visages" | "krea" | "image_agrandie";

export interface Fiche {
  nom: string;
  consigne: string;
  parametres: Record<string, unknown>;
  /** L'identifiant du plan dont celui-ci reprend l'image ou la vidéo. */
  source: string;
  /** Temps maximal accordé au plan ; vide : calculé d'après la durée habituelle. */
  minutes: string;
}

export interface PlanPrepare extends Fiche {
  identifiant: string; workflow: string;
  /** Le projet où ranger le rendu ; vide : Studio-sans-projet. */
  projet?: string;
}

export const FICHE_VIDE: Fiche = { nom: "", consigne: "", parametres: {}, source: "", minutes: "" };

/** Toujours posés par le Studio lui-même, jamais montrés. */
const TUS = new Set(["prompt", "prefixe"]);
const MEDIAS = new Set(["image", "images", "audio", "video"]);

export const vide = (v: unknown) => v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);
export const valeurDe = (fiche: WorkflowDTO, f: Fiche, cle: string) => (cle in f.parametres ? f.parametres[cle] : fiche.parametres[cle]?.defaut);
export const changee = (p: ParametreWorkflowDTO, v: unknown) => JSON.stringify(v) !== JSON.stringify(p.defaut);

export function reglagesDe(fiche: WorkflowDTO, groupe: "essentiel" | "avance"): [string, ParametreWorkflowDTO][] {
  return Object.entries(fiche.parametres).filter(([k, p]) => !TUS.has(k) && (p.groupe ?? "avance") === groupe);
}

/** Les réglages changés, médias compris ou non. */
export function changes(fiche: WorkflowDTO, f: Fiche, medias = true): Record<string, unknown> {
  return Object.fromEntries(Object.entries(f.parametres).filter(([k, v]) => {
    const p = fiche.parametres[k];
    return p && changee(p, v) && (medias || !MEDIAS.has(p.genre ?? "")) && !(v === "" || v === null || v === undefined);
  }));
}

/** La longueur que H3 accepte : 17n + 5 images à 24 im/s, au moins la durée demandée (`reglages.images_h3`). */
export function imagesH3(secondes: number): number {
  const n = Math.max(5, Math.round(secondes * 24));
  return n + (((5 - n) % 17) + 17) % 17;
}

/** Les images que la consigne cite, dans l'ordre de `<Picture N>`. Une source encore à rendre compte pour une place. */
export function imagesCitees(workflow: string, fiche: WorkflowDTO, f: Fiche): string[] {
  const refs = (valeurDe(fiche, f, "references") as string[] | null | undefined) ?? [];
  const depart = f.source && fiche.enchaine?.[1] === "image" ? "" : (valeurDe(fiche, f, fiche.enchaine?.[0] ?? "") as string | undefined);
  if (workflow === "h3_brouillon") {
    const attendu = Boolean(f.source) || !vide(depart);
    return attendu && valeurDe(fiche, f, "depart_en_reference") ? [depart ?? "", ...refs.filter((r) => r !== depart)] : refs;
  }
  if (fiche.parametres.references) return refs;
  return Object.entries(fiche.parametres).filter(([, p]) => p.genre === "image")
    .map(([k]) => String(valeurDe(fiche, f, k) ?? "")).filter(Boolean);
}

export function manque(fiche: WorkflowDTO, f: Fiche): string[] {
  const sorties = Object.entries(fiche.parametres).filter(([k, p]) => {
    if (!p.requis || k === "prefixe") return false;
    if (k === "prompt") return !f.consigne.trim();
    return vide(valeurDe(fiche, f, k)) && !(f.source && fiche.enchaine?.[0] === k);
  });
  return sorties.map(([k, p]) => (k === "prompt" ? "la consigne" : p.libelle ?? k));
}

export const minutesHabituelles = (fiche: WorkflowDTO) => fiche.minutes_mesurees ?? fiche.minutes ?? 10;
/** Six fois la durée habituelle : un encodage de clip ou une taille double tient dedans, un rendu figé finit par s'arrêter. */
export const minutesMax = (fiche: WorkflowDTO, f: Fiche) => Number(f.minutes) || Math.max(30, Math.ceil((fiche.minutes ?? 10) * 6));

const propre = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\w-]+/g, "_").replace(/^_+|_+$/g, "");

/** Un nom lisible et libre : c'est aussi celui du fichier rendu. Il commence par le film : « Plan_2_Video » existait dans deux projets, et la
 *  vidéo de l'un s'affichait dans l'autre (2026-12-30). */
export function nommer(fiche: WorkflowDTO, f: Fiche, pris: string[], projet = "", quand = new Date()): string {
  const deux = (n: number) => String(n).padStart(2, "0");
  const base = propre(f.nom) || `${fiche.etape ?? "plan"}_${deux(quand.getDate())}${deux(quand.getMonth() + 1)}_${deux(quand.getHours())}${deux(quand.getMinutes())}`;
  const film = propre(projet);
  const entier = film && !`${base}_`.toLowerCase().startsWith(`${film}_`.toLowerCase()) ? `${film}_${base}` : base;
  let nom = entier;
  for (let i = 2; pris.includes(nom); i += 1) nom = `${entier}_${i}`;
  return nom;
}

export function aSoumettre(p: PlanPrepare, fiche: WorkflowDTO) {
  const dossier = String(fiche.parametres.prefixe?.defaut ?? "Studio-sans-projet/plan").replace(/\/[^/]*$/, "");
  return {
    identifiant: p.identifiant, gabarit: p.workflow, consigne: p.consigne,
    parametres: { ...changes(fiche, p), ...(fiche.parametres.prefixe ? { prefixe: `${dossier}/${p.identifiant}` } : {}) },
    ...(p.source ? { depend_de: p.source } : {}),
    ...(p.projet ? { projet: p.projet } : {}),
    minutes: minutesMax(fiche, p),
    minutes_prevues: minutesHabituelles(fiche),
  };
}

/** La variante que disent les réglages de la fiche ; rien si l'opérateur a mélangé les réglages de deux modèles. */
export function varianteDe(w: WorkflowDTO, fiche: Fiche): string {
  const cles = new Set((w.variantes ?? []).flatMap((x) => Object.keys(x.valeurs)));
  return w.variantes?.find((x) => [...cles].every((c) => valeurDe(w, fiche, c) === (x.valeurs[c] ?? w.parametres[c]?.defaut)))?.libelle ?? "";
}

/** Passer à une variante : ses réglages remplacent ceux de l'autre, le reste de la fiche ne bouge pas. */
export function choisirVariante(w: WorkflowDTO, fiche: Fiche, libelle: string): Fiche {
  const p = { ...fiche.parametres };
  for (const x of w.variantes ?? []) for (const c of Object.keys(x.valeurs)) delete p[c];
  return { ...fiche, parametres: { ...p, ...w.variantes?.find((x) => x.libelle === libelle)?.valeurs } };
}

const nomNu = (c: unknown) => String(c ?? "").split(/[\\/]/).pop()!.replace(/\.[^.]+$/, "");
/** Une recette garde le nom de la copie déposée chez ComfyUI (« studio_Zeus_db043e3c.png »), la fiche le chemin d'origine. */
const memeMedia = (a: unknown, b: unknown): boolean => {
  const x = [a].flat().filter((v) => !vide(v)).map(nomNu), y = [b].flat().filter((v) => !vide(v)).map(nomNu);
  return x.length === y.length && x.every((n, i) => n.includes(y[i]) || y[i].includes(n));
};

/**
 * Les réglages d'un essai, à montrer à côté de lui. Si la fiche de l'étape est celle qui l'a fait, on la garde : elle nomme les planches du
 * film, la recette seulement leurs copies. La graine seule ne compte pas, trois essais lancés ensemble n'ont qu'elle de différent.
 * `source` : le réglage que l'étape d'avant remplit, qui suit le film et non la recette.
 */
export function ficheDeLEssai(w: WorkflowDTO, workflow: string, f: Fiche, r: RecetteDTO, source = ""): { fiche: Fiche; meme: boolean } {
  const { prefixe: _prefixe, ...parametres } = r.parametres;
  if (source) delete parametres[source];
  const recette: Fiche = { ...FICHE_VIDE, consigne: r.consigne, parametres };
  const meme = workflow === r.workflow && f.consigne.trim() === r.consigne.trim() && Object.entries(w.parametres).every(([k, p]) => {
    if (TUS.has(k) || k === "graine" || k === source) return true;
    const a = valeurDe(w, f, k), b = valeurDe(w, recette, k);
    return MEDIAS.has(p.genre ?? "") ? memeMedia(a, b) : JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  });
  if (!meme) return { fiche: recette, meme };
  const { graine: _graine, ...reste } = f.parametres;
  return { fiche: { ...f, parametres: "graine" in parametres ? { ...reste, graine: parametres.graine } : reste }, meme };
}

/** Ce qu'un workflow peut donner au suivant. */
export function peutFournir(sortie: "image" | "video", attendu: "image" | "video"): boolean {
  return sortie === attendu;
}

/** Où un fichier peut aller : chaque réglage qui accepte son genre. */
export function destinations(workflows: Record<string, WorkflowDTO>, genre: GenreMedia) {
  return Object.entries(workflows).flatMap(([workflow, w]) => Object.entries(w.parametres)
    .filter(([, p]) => p.genre === genre || (genre === "image" && p.genre === "images"))
    .map(([cle, p]) => ({ workflow, cle, libelle: `${w.titre} · ${p.libelle}` })));
}

/** Poser un fichier dans un réglage : une liste de références s'allonge, une case se remplace. */
export function poser(fiche: WorkflowDTO, f: Fiche, cle: string, valeur: string): Fiche {
  const p = fiche.parametres[cle];
  const avant = (valeurDe(fiche, f, cle) as string[] | null) ?? [];
  const neuve = p.genre === "images" ? (avant.includes(valeur) ? avant : [...avant, valeur]) : valeur;
  const parametres: Record<string, unknown> = { ...f.parametres, [cle]: neuve };
  // Une image de départ et un clip à prolonger s'excluent : le dernier choisi l'emporte.
  if (cle === "suite") delete parametres.premiere_image;
  if (cle === "premiere_image") delete parametres.suite;
  return { ...f, parametres, source: fiche.enchaine?.[0] === cle || cle === "suite" ? "" : f.source };
}

/** Préréglages et séquence, gardés par le serveur. Les écritures se suivent : la dernière gagne toujours. */
export function useCarnet<T>(nom: NomCarnet, defaut: T) {
  const qc = useQueryClient();
  const cle = ["studio", "carnet", nom];
  const q = useQuery({ queryKey: cle, queryFn: () => studioClient.lireCarnet<T>(nom).then((r) => r.valeur), staleTime: 5000 });
  const suite = useRef<Promise<unknown>>(Promise.resolve());
  const ecrire = useCallback((f: (v: T) => T) => {
    // Rien lu : écrire effacerait ce que l'autre appareil a préparé.
    const avant = qc.getQueryData<T>(["studio", "carnet", nom]);
    if (avant === undefined) return;
    const apres = f(avant);
    qc.setQueryData(["studio", "carnet", nom], apres);
    suite.current = suite.current.then(() => studioClient.ecrireCarnet(nom, apres)).then((r) => {
      if (!r.success) throw new Error(r.error);
    }).catch(() => qc.invalidateQueries({ queryKey: ["studio", "carnet", nom] }));
  }, [qc, nom]);
  return { valeur: q.data ?? defaut, pret: q.data !== undefined, erreur: q.error as Error | null, ecrire };
}

/** Le squelette des six sections que H3 attend, à remplir. */
export const MODELE_H3 = `subject_definitions:
<Subject 1> is …, the … in <Picture 2>.

summary:
[keyframe completion + reference generation] realistic live-action scene that begins from <Picture 1>: …

retention_analysis:
<Picture 1> ([Shot 1] first frame): fully_preserved - same framing, same light.
<Subject 1>: fully_preserved - same face, same hair, same clothes.

detailed_description:
Live-action drama, … light, … palette, shallow depth of field.

[Shot 1] The shot begins from <Picture 1>. A … shot, the camera … . At 00:00.500, <Subject 1> … . At 00:02.000, …

overall_soundscape:
…

non_diegetic_music:
N/A`;
