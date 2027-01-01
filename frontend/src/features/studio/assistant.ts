import type { ActionStudioDTO, BlocDTO, EntreeBibliothequeDTO, FicheRendueDTO, PlanNuitDTO, RegleDTO, RushDTO, TableauDTO, WorkflowDTO } from "@/services/api/studio";
import { FICHE_VIDE, manque, nommer, valeurDe, type Fiche, type PlanPrepare } from "./formulaire";
import { ajouterBloc, ajouterFiche, ajouterPlan, deplacerPlan, genreDe, modifierBloc, modifierFiche, nomDuBloc, OUTILS, resoudre, type Etat } from "./tableau";

/**
 * Le Studio assisté, côté calcul (2026-12-23) : appliquer une action proposée, corriger une règle, comparer deux essais.
 *
 * Tout est pur : une action passe par les mêmes fonctions que les boutons de l'écran, donc « Annuler » la défait.
 */

export const blocDe = (t: TableauDTO, id: string): BlocDTO | EntreeBibliothequeDTO | undefined =>
  t.blocs.find((b) => b.id === id) ?? t.bibliotheque.find((b) => b.id === id);
export const estBloc = (b: FicheRendueDTO): b is BlocDTO => "colonne" in b && "plan" in b;

export const nomDuLieu = (t: TableauDTO, b: BlocDTO | EntreeBibliothequeDTO): string =>
  (estBloc(b) ? `${t.plans.find((p) => p.id === b.plan)?.nom ?? "Plan"}, ${nomDuBloc(b).toLowerCase()}` : b.nom);

function poserFiche(t: TableauDTO, id: string, f: (fiche: Fiche) => Fiche): TableauDTO {
  const b = blocDe(t, id);
  if (!b) return t;
  const fiche = f(b.fiche);
  return estBloc(b) ? modifierBloc(t, id, { fiche }) : modifierFiche(t, id, { fiche });
}

/** Le tableau une fois l'action appliquée ; le même s'il n'y a plus rien à faire. Un rendu ne passe pas par ici. */
export function appliquer(t: TableauDTO, a: ActionStudioDTO): TableauDTO {
  if (a.type === "consigne" && a.bloc) return poserFiche(t, a.bloc, (f) => ({ ...f, consigne: a.apres }));
  if (a.type === "reglage" && a.bloc) return poserFiche(t, a.bloc, (f) => ({ ...f, parametres: { ...f.parametres, ...a.reglages } }));
  if (a.type === "fiche" && a.genre) {
    const [avecFiche, neuve] = ajouterFiche(t, a.genre, [], a.nom);
    return modifierFiche(avecFiche, neuve.id, { fiche: { ...neuve.fiche, consigne: a.consigne ?? "" } });
  }
  if (a.type === "plan") {
    const [avecPlan, plan] = ajouterPlan(t, a.nom, a.texte);
    // Personnage, Décor et Accessoire passent aussi par Krea 2 : pris les premiers, ils vont dans la bibliothèque, jamais dans un plan.
    const dansUnPlan = (o: (typeof OUTILS)[number]) => o.colonne === "image" || o.colonne === "video";
    const outil = OUTILS.find((o) => o.workflow === (a.workflow ?? "h3_image_cle") && dansUnPlan(o)) ?? OUTILS.find((o) => o.id === "cle")!;
    const [avecBloc, bloc] = ajouterBloc(avecPlan, outil, undefined, plan.id);
    const fini = modifierBloc(avecBloc, bloc.id, { fiche: { ...FICHE_VIDE, consigne: a.consigne || a.texte || "" } });
    const rang = t.plans.findIndex((p) => p.id === a.apres_plan);
    return rang < 0 ? fini : deplacerPlan(fini, plan.id, rang + 1);
  }
  return t;
}

/** Pourquoi cette action ne peut plus s'appliquer telle quelle : le bloc a disparu, ou l'opérateur l'a retouché depuis. */
export function depassee(t: TableauDTO, a: ActionStudioDTO): string {
  if (a.type === "plan" || a.type === "fiche") return "";
  const b = a.bloc ? blocDe(t, a.bloc) : undefined;
  if (!b) return "Cette étape n'est plus dans le film.";
  if (a.type === "consigne" && b.fiche.consigne.trim() !== a.avant.trim()) return "Tu as changé la consigne depuis : l'appliquer remplacera ta version.";
  return "";
}

/** Ce qui partirait à la file pour ce bloc, ou pourquoi il ne peut pas partir. */
export function planDuBloc(b: BlocDTO | EntreeBibliothequeDTO, t: TableauDTO, w: WorkflowDTO | undefined, etat: (x: FicheRendueDTO) => Etat, pris: string[], projet: string):
  { plan?: PlanPrepare; raison?: string } {
  if (!w) return { raison: "cet outil n'est plus proposé" };
  if (w.pret === false) return { raison: `modèle absent : ${w.manquants.join(", ")}` };
  const { fiche, attend } = estBloc(b) ? resoudre(b, t, w, etat) : { fiche: { ...b.fiche, source: "" }, attend: undefined };
  if (attend) return { raison: attend === "prepare" ? "ce dont il part n'est pas encore lancé" : attend };
  const absents = manque(w, fiche);
  if (absents.length) return { raison: `il manque ${absents.join(", ")}` };
  const nom = estBloc(b) ? `${t.plans.find((p) => p.id === b.plan)?.nom ?? ""} ${nomDuBloc(b)}` : b.nom;
  return { plan: { ...fiche, workflow: b.workflow, identifiant: nommer(w, { ...fiche, nom: fiche.nom || nom }, pris, projet), ...(projet ? { projet } : {}) } };
}

/** Poser la correction d'une règle dans la fiche. `taille` règle deux champs d'un coup. */
export function corriger(f: Fiche, c: NonNullable<RegleDTO["correction"]>): Fiche {
  if (!c.champ) return f;
  if (c.champ === "consigne") return { ...f, consigne: String(c.valeur ?? "") };
  if (c.champ === "taille") { const [largeur, hauteur] = c.valeur as [number, number]; return { ...f, parametres: { ...f.parametres, largeur, hauteur } }; }
  const parametres: Record<string, unknown> = { ...f.parametres, [c.champ]: c.valeur };
  if (c.champ === "voix") delete parametres.reference_audio;
  return { ...f, parametres };
}

/* ── Avant et après, mot à mot ─────────────────────────────────────────── */

export interface Morceau { texte: string; change: boolean }

/** Les mots partis et les mots neufs : dans une consigne de 400 mots, trois changent et l'œil ne les trouve pas seul. */
export function differences(avant: string, apres: string): { avant: Morceau[]; apres: Morceau[] } {
  const a = avant.match(/\s+|\S+/g) ?? [], b = apres.match(/\s+|\S+/g) ?? [];
  if (a.length * b.length > 4_000_000) return { avant: [{ texte: avant, change: true }], apres: [{ texte: apres, change: true }] };
  const n = a.length, m = b.length, l = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) for (let j = m - 1; j >= 0; j -= 1) l[i][j] = a[i] === b[j] ? l[i + 1][j + 1] + 1 : Math.max(l[i + 1][j], l[i][j + 1]);
  const x: Morceau[] = [], y: Morceau[] = [];
  const ajouter = (s: Morceau[], texte: string, change: boolean) => { const d = s[s.length - 1]; if (d && d.change === change) d.texte += texte; else s.push({ texte, change }); };
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) { ajouter(x, a[i], false); ajouter(y, b[j], false); i += 1; j += 1; }
    else if (j >= m || (i < n && l[i + 1][j] >= l[i][j + 1])) { ajouter(x, a[i], true); i += 1; }
    else { ajouter(y, b[j], true); j += 1; }
  }
  return { avant: x, apres: y };
}

/* ── Deux essais côte à côte ───────────────────────────────────────────── */

export const dire = (v: unknown): string => {
  if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return "aucun";
  if (typeof v === "boolean") return v ? "oui" : "non";
  if (Array.isArray(v)) return v.map((x) => (x && typeof x === "object" && "nom" in x ? `${court(String(x.nom))} ${String((x as { force?: number }).force ?? "")}`.trim() : court(String(x)))).join(", ");
  return typeof v === "string" ? court(v) : String(v).replace(".", ",");
};
const court = (s: string) => (s.split(/[\\/]/).pop() ?? s).replace(/\.(safetensors|gguf)$/i, "");

export interface LigneReglage { cle: string; libelle: string; a: string; b: string; change: boolean }

/** Les réglages des deux essais, les différents d'abord ; un réglage absent vaut le défaut du workflow. */
export function comparerReglages(a: RushDTO["recette"], b: RushDTO["recette"], workflows: Record<string, WorkflowDTO>): LigneReglage[] {
  if (!a || !b) return [];
  const wa = workflows[a.workflow], wb = workflows[b.workflow];
  const cles = [...new Set([...Object.keys(a.parametres), ...Object.keys(b.parametres)])].filter((k) => k !== "prefixe");
  const valeur = (w: WorkflowDTO | undefined, p: Record<string, unknown>, cle: string) => dire(w ? valeurDe(w, { ...FICHE_VIDE, parametres: p }, cle) : p[cle]);
  const lignes = cles.map((cle) => {
    const x = valeur(wa, a.parametres, cle), y = valeur(wb, b.parametres, cle);
    return { cle, libelle: wa?.parametres[cle]?.libelle ?? wb?.parametres[cle]?.libelle ?? cle, a: x, b: y, change: x !== y };
  });
  if (a.workflow !== b.workflow) lignes.unshift({ cle: "workflow", libelle: "Outil", a: wa?.titre ?? a.workflow, b: wb?.titre ?? b.workflow, change: true });
  return lignes.sort((x, y) => Number(y.change) - Number(x.change));
}

/* ── Rushes et file : le nom du plan d'abord ───────────────────────────── */

const TYPES: [RegExp, string][] = [
  [/^h3_image_cle$/, "Image clé"], [/^krea2_/, "Image Krea"], [/^(h3_brouillon|ltx_video)$/, "Vidéo"], [/^recavsr$/, "Agrandi"], [/^h3_visages$/, "Visages"],
  [/^(kandinsky_image|recavsr_image)$/, "Image agrandie"],
];
const DOSSIERS: Record<string, string> = { exports: "Film exporté", montage: "Montage", voix: "Voix", agrandis: "Agrandi", cles: "Image clé", brouillons: "Vidéo", visages: "Visages", krea: "Image Krea" };

/** Un nom de fichier dit pour être lu : sans le numéro de ComfyUI ni les soulignés. */
export const nomLisible = (chemin: string) =>
  (chemin.split(/[\\/]/).pop() ?? chemin).replace(/\.[^.]+$/, "").replace(/-audio$/, "").replace(/_\d{5}_?$/, "").replace(/_+/g, " ").trim();

/** « La chute » en grand, « Agrandi · chute 2 » dessous : dix « Promethee_agrandi… » ne se distinguaient pas. */
export function etiquetteDuRush(f: Pick<RushDTO, "chemin" | "genre" | "plan" | "recette">): { titre: string; type: string; fichier: string } {
  const fichier = nomLisible(f.chemin);
  const w = f.recette?.workflow ?? "";
  const suite = w === "h3_brouillon" && Boolean(f.recette?.parametres.suite);
  const parent = f.chemin.split(/[\\/]/).slice(-2)[0] ?? "";
  const type = suite ? "Suite" : TYPES.find(([m]) => m.test(w))?.[1] ?? DOSSIERS[parent] ?? { video: "Vidéo", audio: "Son", image: "Image" }[f.genre];
  return { titre: f.plan || fichier, type, fichier: f.plan ? fichier : "" };
}

export type Situations = Record<string, { projet: string; plan: string }>;
export const plansDuProjet = (plans: PlanNuitDTO[], situations: Situations, projet: string) => plans.filter((p) => (situations[p.identifiant]?.projet ?? "") === projet);

/* ── Les plans voisins, pour le raccord ────────────────────────────────── */

/** Les vidéos retenues juste avant et juste après ce plan dans le film. */
export function voisinsDe(t: TableauDTO, planId: string, film: { plan: { id: string; nom: string }; chemin: string }[]): { avant?: { chemin: string; nom: string }; apres?: { chemin: string; nom: string } } {
  const i = t.plans.findIndex((p) => p.id === planId);
  const de = (j: number) => { const p = t.plans[j]; const f = p && film.find((x) => x.plan.id === p.id); return f && genreDe(f.chemin) === "video" ? { chemin: f.chemin, nom: p.nom } : undefined; };
  if (i < 0) return {};
  const avant = de(i - 1), apres = de(i + 1);
  return { ...(avant ? { avant } : {}), ...(apres ? { apres } : {}) };
}
