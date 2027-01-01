import type {
  BlocDTO, EntreeBibliothequeDTO, FicheRendueDTO, GenreMedia, PlanNuitDTO, PlanTableauDTO, RushDTO, TableauDTO, WorkflowDTO,
} from "@/services/api/studio";
import { FICHE_VIDE, type Etape, type Fiche, type PlanPrepare } from "./formulaire";

/**
 * Le film d'un projet : des plans dans l'ordre, et pour chacun ses étapes.
 *
 * Tout ici est pur : ces fonctions reçoivent un tableau et en rendent un autre. Le serveur ne garde que des renvois vers
 * des fichiers ; effacer un bloc n'efface aucun rendu.
 */
export type Colonne = BlocDTO["colonne"];
export const COLONNES: { id: Colonne | "montage"; titre: string }[] = [
  { id: "image", titre: "1. Image" }, { id: "video", titre: "2. Vidéo" }, { id: "suite", titre: "Suite" },
  { id: "finition", titre: "3. Finition" }, { id: "montage", titre: "4. Montage" },
];

/** Ce qu'on peut ajouter. `attend` : le genre de fichier dont l'outil part, lu dans la colonne précédente. */
export interface Outil {
  id: string; nom: string; aide: string; workflow: string; colonne: Colonne | EntreeBibliothequeDTO["genre"]; attend?: "image" | "video";
  parametres?: Record<string, unknown>;
}
export const OUTILS: Outil[] = [
  { id: "personnage", nom: "Personnage", aide: "Une planche à cinq vues, réutilisable dans tous les plans", workflow: "krea2_image", colonne: "personnage",
    parametres: { modele: "KreaNoct_V6_int8_convrot.safetensors", graine: 9202, largeur: 2432, hauteur: 1088 } },
  { id: "decor", nom: "Décor", aide: "Un lieu, en panoramique", workflow: "krea2_image", colonne: "decor", parametres: { largeur: 2560, hauteur: 1088 } },
  // 2026-12-19 : demande de l'opérateur, les armes et objets (épées de Bleach) n'étaient ni des personnages ni des décors.
  { id: "accessoire", nom: "Accessoire", aide: "Une arme ou un objet, en planche à trois vues", workflow: "krea2_image", colonne: "accessoire",
    parametres: { modele: "KreaNoct_V6_int8_convrot.safetensors", graine: 9202, largeur: 1920, hauteur: 1088 } },
  { id: "cle", nom: "Image clé", aide: "La première image d'un nouveau plan", workflow: "h3_image_cle", colonne: "image" },
  // 2026-12-19 : demande de l'opérateur, Krea 2 (Ray, Noct) aussi pour les images clés, à côté de H3 Image.
  { id: "cle_krea", nom: "Image clé (Krea 2)", aide: "La première image d'un plan, par Ray ou Noct, sans références", workflow: "krea2_image",
    colonne: "image", parametres: { largeur: 1920, hauteur: 1088 } },
  { id: "retoucher", nom: "Retoucher", aide: "Changer un détail d'une image", workflow: "krea2_retouche", colonne: "image", attend: "image" },
  { id: "affiner", nom: "Affiner", aide: "Redonner du détail à une image", workflow: "krea2_passe", colonne: "image", attend: "image" },
  { id: "agrandir_image", nom: "Agrandir une image", aide: "Pour l'impression ou la couverture", workflow: "kandinsky_image", colonne: "image", attend: "image" },
  { id: "video", nom: "Vidéo", aide: "Une image qui prend vie, avec le son", workflow: "h3_brouillon", colonne: "video", attend: "image" },
  // 2026-12-31 : demande de l'opérateur, un moteur que la licence de H3 n'empêche pas d'employer en Europe.
  { id: "video_ltx", nom: "Vidéo (LTX 2.5)", aide: "Une image qui prend vie, avec le son, sans les limites de licence de H3", workflow: "ltx_video", colonne: "video", attend: "image" },
  { id: "suite", nom: "Prolonger", aide: "Le plan continue sans coupure", workflow: "h3_brouillon", colonne: "suite", attend: "video" },
  { id: "visages", nom: "Corriger les visages", aide: "Refait les petits visages d'un plan", workflow: "h3_visages", colonne: "finition", attend: "video" },
  { id: "agrandir", nom: "Agrandir la vidéo", aide: "Le plan en pleine taille", workflow: "recavsr", colonne: "finition", attend: "video" },
];

const TOUS_LES_OUTILS: Outil[] = OUTILS.map((o) => ({ ...o, parametres: o.parametres && { ...o.parametres } }));

/** Ce que cette machine sait rendre. Une carte de 8 Go n'a ni H3 Image, ni KreaNoct, ni Kandinsky : « Première image clé » et « Personnage »
 *  s'ouvraient sur un modèle absent, « Agrandir une image » sur une fiche vide, et rien ne le disait avant le clic (2026-12-28). */
export function suivreLeCatalogue(workflows: Record<string, WorkflowDTO>): void {
  if (!Object.keys(workflows).length) return;
  // Repartir de la liste complète : un modèle installé depuis la dernière lecture rend son outil, sans recharger la page.
  OUTILS.splice(0, OUTILS.length, ...TOUS_LES_OUTILS.map((o) => ({ ...o, parametres: o.parametres && { ...o.parametres } })));
  const pret = (nom: string) => workflows[nom] !== undefined && workflows[nom].pret !== false;
  const remplacer = (id: string, workflow: string) => {
    const o = OUTILS.find((x) => x.id === id);
    if (!o || pret(o.workflow) || !pret(workflow)) return;
    o.workflow = workflow;
    delete o.parametres;
  };
  remplacer("cle", "krea2_image");
  remplacer("agrandir_image", "recavsr_image");
  remplacer("video", "ltx_video");
  for (const o of OUTILS) {
    const w = workflows[o.workflow], p = o.parametres;
    if (w?.pret === false && !o.nom.includes("absent")) Object.assign(o, { nom: `${o.nom} (modèle absent)`, aide: "Son modèle n'est pas installé sur ce PC" });
    if (!w || !p) continue;
    const modeles = w.parametres.modele?.choix ?? [];
    if (p.modele && modeles.length && !modeles.includes(String(p.modele))) { delete p.modele; delete p.graine; }
    const grande = [...(w.tailles ?? [])].sort((x, y) => y.largeur * y.hauteur - x.largeur * x.hauteur || y.largeur - x.largeur)[0];
    if (grande && Number(p.largeur) * Number(p.hauteur) > grande.largeur * grande.hauteur) Object.assign(p, { largeur: grande.largeur, hauteur: grande.hauteur });
  }
  const cle = OUTILS.find((o) => o.id === "cle"), video = OUTILS.find((o) => o.id === "video");
  for (let i = OUTILS.length - 1; i >= 0; i -= 1) {
    if (!workflows[OUTILS[i].workflow] || (OUTILS[i].id === "cle_krea" && cle?.workflow === "krea2_image") || (OUTILS[i].id === "video_ltx" && video?.workflow === "ltx_video")) OUTILS.splice(i, 1);
  }
}

export const TABLEAU_VIDE: TableauDTO = { revision: 0, plans: [], blocs: [], bibliotheque: [], montage: null, versions: [] };

export const ETAPE_DE: Record<string, Etape[]> = {
  image: ["cle", "krea", "image_agrandie"], video: ["brouillon"], suite: ["brouillon"], finition: ["agrandir", "visages"], bibliotheque: ["krea", "cle"],
};

const libre = (pris: string[], tete: string) => {
  let n = pris.length + 1;
  while (pris.includes(`${tete}_${n}`)) n += 1;
  return `${tete}_${n}`;
};

export const genreDe = (chemin: string): GenreMedia =>
  /\.(mp4|webm|mov)$/i.test(chemin) ? "video" : /\.(wav|mp3|flac)$/i.test(chemin) ? "audio" : "image";

const rendue = (id: string, workflow: string, parametres: Record<string, unknown> = {}): FicheRendueDTO =>
  ({ id, workflow, fiche: { ...FICHE_VIDE, parametres }, rendus: [], fichiers: [], choisi: "" });

export function ajouterPlan(t: TableauDTO, nom = "", texte = ""): [TableauDTO, PlanTableauDTO] {
  const id = libre(t.plans.map((p) => p.id), "plan");
  const plan: PlanTableauDTO = { id, nom: nom || `Plan ${t.plans.length + 1}`, ...(texte ? { texte } : {}) };
  return [{ ...t, plans: [...t.plans, plan] }, plan];
}

/** Ajouter une étape, sur la ligne du bloc d'où elle part ; sans bloc, sur une nouvelle ligne. */
export function ajouterBloc(t: TableauDTO, outil: Outil, depuis?: BlocDTO, planVoulu?: string): [TableauDTO, BlocDTO] {
  let tableau = t;
  let plan = depuis?.plan ?? planVoulu ?? "";
  if (!plan) { const [apres, neuf] = ajouterPlan(t); tableau = apres; plan = neuf.id; }
  const source = depuis && outil.attend && genreDuBloc(depuis) === outil.attend ? depuis.id : "";
  const bloc: BlocDTO = {
    ...rendue(libre(t.blocs.map((b) => b.id), "bloc"), outil.workflow, outil.parametres), plan, colonne: outil.colonne as Colonne, source,
  };
  return [{ ...tableau, blocs: [...tableau.blocs, bloc] }, bloc];
}

export const GENRES: Record<EntreeBibliothequeDTO["genre"], { titre: string; pluriel: string }> = {
  personnage: { titre: "Personnage", pluriel: "personnages" }, decor: { titre: "Décor", pluriel: "décors" }, accessoire: { titre: "Accessoire", pluriel: "accessoires" },
};
const NOUVEAU: Record<EntreeBibliothequeDTO["genre"], string> = { personnage: "Nouveau", decor: "Nouveau décor", accessoire: "Nouvel accessoire" };

export function ajouterFiche(t: TableauDTO, genre: EntreeBibliothequeDTO["genre"], fichiers: string[] = [], nom = ""): [TableauDTO, EntreeBibliothequeDTO] {
  const outil = OUTILS.find((o) => o.id === genre)!;
  const entree: EntreeBibliothequeDTO = {
    ...rendue(libre(t.bibliotheque.map((b) => b.id), "fiche"), outil.workflow, outil.parametres), genre,
    nom: nom || NOUVEAU[genre], fichiers, choisi: fichiers[0] ?? "",
  };
  return [{ ...t, bibliotheque: [...t.bibliotheque, entree] }, entree];
}

/** Un rush déjà rendu, posé dans un plan : c'est ainsi que les anciens projets, sans recette, entrent dans l'écran. */
export function poserRush(t: TableauDTO, rush: Pick<RushDTO, "absolu" | "recette">, planVoulu: string, colonne?: Colonne): TableauDTO {
  const ou = colonne ?? (genreDe(rush.absolu) === "image" ? "image" : "video");
  const r = rush.recette;
  const avant = t.blocs.filter((b) => b.plan === planVoulu && b.choisi && COLONNES.findIndex((c) => c.id === b.colonne) < COLONNES.findIndex((c) => c.id === ou));
  const [apres, bloc] = ajouterBloc(t, { id: "", nom: "", aide: "", workflow: r?.workflow || { image: "h3_image_cle", video: "h3_brouillon", suite: "h3_brouillon", finition: "recavsr" }[ou], colonne: ou }, undefined, planVoulu || undefined);
  const { prefixe: _prefixe, ...parametres } = r?.parametres ?? {};
  return modifierBloc(apres, bloc.id, {
    fichiers: [rush.absolu], choisi: rush.absolu, source: avant[avant.length - 1]?.id ?? "", rendus: r ? [r.identifiant] : [],
    ...(r ? { fiche: { ...FICHE_VIDE, consigne: r.consigne, parametres } } : {}),
  });
}

export const modifierBloc = (t: TableauDTO, id: string, x: Partial<BlocDTO>): TableauDTO =>
  ({ ...t, blocs: t.blocs.map((b) => (b.id === id ? { ...b, ...x } : b)) });
export const modifierFiche = (t: TableauDTO, id: string, x: Partial<EntreeBibliothequeDTO>): TableauDTO =>
  ({ ...t, bibliotheque: t.bibliotheque.map((b) => (b.id === id ? { ...b, ...x } : b)) });
export const modifierPlan = (t: TableauDTO, id: string, x: Partial<PlanTableauDTO>): TableauDTO =>
  ({ ...t, plans: t.plans.map((p) => (p.id === id ? { ...p, ...x } : p)) });

/** Retirer un bloc : ce qui en partait se rattache à ce dont il partait. Les fichiers restent dans les rushes. */
export function retirerBloc(t: TableauDTO, id: string): TableauDTO {
  const parti = t.blocs.find((b) => b.id === id);
  return { ...t, blocs: t.blocs.filter((b) => b.id !== id).map((b) => (b.source === id ? { ...b, source: parti?.source ?? "" } : b)) };
}
export const retirerPlan = (t: TableauDTO, id: string): TableauDTO => {
  const partis = new Set(t.blocs.filter((b) => b.plan === id).map((b) => b.id));
  return { ...t, plans: t.plans.filter((p) => p.id !== id), blocs: t.blocs.filter((b) => b.plan !== id).map((b) => (partis.has(b.source) ? { ...b, source: "" } : b)) };
};

/** Changer une ligne de place, ou un bloc de ligne (glisser-déposer). */
export function deplacerPlan(t: TableauDTO, id: string, vers: number): TableauDTO {
  const plan = t.plans.find((p) => p.id === id);
  if (!plan) return t;
  const reste = t.plans.filter((p) => p.id !== id);
  reste.splice(Math.max(0, Math.min(reste.length, vers)), 0, plan);
  return { ...t, plans: reste };
}
export const deplacerBloc = (t: TableauDTO, id: string, plan: string): TableauDTO =>
  (t.blocs.find((b) => b.id === id)?.plan === plan ? t : modifierBloc(t, id, { plan }));

const SORTIE_IMAGE = new Set(["h3_image_cle", "krea2_image", "krea2_retouche", "krea2_passe", "kandinsky_image", "recavsr_image"]);
export const genreDuBloc = (b: Pick<FicheRendueDTO, "choisi" | "workflow">): GenreMedia =>
  (b.choisi ? genreDe(b.choisi) : SORTIE_IMAGE.has(b.workflow) ? "image" : "video");

/** Ce qu'on peut faire après ce bloc. */
/** La suite habituelle d'abord : une image devient une vidéo. */
export const etapesSuivantes = (b: BlocDTO) => OUTILS.filter((o) => o.attend === genreDuBloc(b)).sort((x, y) => rangDeSuite(x) - rangDeSuite(y));
const rangDeSuite = (o: Outil) => (o.nom.includes("absent") ? 2 : o.id === "video" ? 0 : 1);

const NOMS: Record<string, string> = {
  h3_image_cle: "Image clé", krea2_image: "Image", krea2_retouche: "Retouche", krea2_passe: "Affinée", kandinsky_image: "Agrandie", recavsr_image: "Agrandie",
  h3_brouillon: "Vidéo", ltx_video: "Vidéo LTX", recavsr: "Agrandi", h3_visages: "Visages",
};
export const nomDuBloc = (b: BlocDTO) => (b.colonne === "suite" ? "Suite" : NOMS[b.workflow] ?? b.workflow);

/* ── L'état d'un bloc ──────────────────────────────────────────────────── */

export type EtatBloc = "faire" | "prepare" | "attente" | "cours" | "echec" | "pret";
export interface Etat { etat: EtatBloc; libelle: string; part?: number; raison?: string; identifiant?: string }

/** Où en est ce bloc, d'après la file, les plans préparés et ses fichiers. `habituel` : minutes d'un rendu ordinaire. */
export function etatDe(b: FicheRendueDTO, file: PlanNuitDTO[], prepares: PlanPrepare[], habituel: (w: string) => number, maintenant: number): Etat {
  const miens = file.filter((p) => b.rendus.includes(p.identifiant));
  const cours = miens.find((p) => p.etat === "en_cours");
  if (cours) {
    const passe = cours.debut ? (maintenant - cours.debut) / 60 : 0;
    const total = Math.max(0.5, habituel(b.workflow));
    const reste = Math.ceil(total - passe);
    return { etat: "cours", identifiant: cours.identifiant, part: Math.min(0.97, Math.max(0, passe / total)), libelle: reste > 0 ? `reste ${reste} min` : "bientôt fini" };
  }
  const attente = miens.find((p) => p.etat === "en_attente");
  if (attente) return { etat: "attente", libelle: "En file", identifiant: attente.identifiant };
  const prepare = prepares.find((p) => b.rendus.includes(p.identifiant));
  if (prepare) return { etat: "prepare", libelle: "Préparé", identifiant: prepare.identifiant };
  const dernier = miens.find((p) => p.identifiant === b.rendus[b.rendus.length - 1]);
  if (dernier && ["echoue", "abandonne"].includes(dernier.etat)) {
    return { etat: "echec", libelle: dernier.etat === "echoue" ? "Échec" : dernier.raison.startsWith("rendu arrêté") ? "Arrêté" : "Pas lancé", raison: dernier.raison, identifiant: dernier.identifiant };
  }
  return b.fichiers.length ? { etat: "pret", libelle: b.fichiers.length > 1 ? `Prêt, ${b.fichiers.length} essais` : "Prêt" } : { etat: "faire", libelle: "À faire" };
}

/* ── D'où part un bloc ─────────────────────────────────────────────────── */

/** Le réglage que remplit la source : le clip à prolonger pour une suite, sinon ce que le workflow attend du précédent. */
export const cleDeSource = (b: Pick<BlocDTO, "colonne">, w?: WorkflowDTO): [string, "image" | "video"] | null =>
  (b.colonne === "suite" ? ["suite", "video"] : w?.enchaine ?? null);

/**
 * La fiche telle qu'elle partira : la source devient un fichier si elle est rendue, sinon le nom du plan à attendre.
 * `attend` dit pourquoi on ne peut pas encore lancer.
 */
export function resoudre(b: BlocDTO, t: TableauDTO, w: WorkflowDTO | undefined, etatSource: (x: BlocDTO) => Etat): { fiche: Fiche; source?: BlocDTO; attend?: string } {
  const fiche: Fiche = { ...b.fiche, source: "" };
  const lien = cleDeSource(b, w);
  const source = t.blocs.find((x) => x.id === b.source);
  if (!lien || !source) return { fiche };
  const [cle, genre] = lien;
  if (source.choisi && genreDe(source.choisi) === genre) return { fiche: { ...fiche, parametres: { ...fiche.parametres, [cle]: source.choisi } }, source };
  const e = etatSource(source);
  const parametres = { ...fiche.parametres }; delete parametres[cle];
  if (e.identifiant && ["cours", "attente", "prepare"].includes(e.etat)) {
    // La file ne sait enchaîner que le réglage prévu par le workflow ; un clip à prolonger doit déjà exister.
    if (b.colonne === "suite") return { fiche: { ...fiche, parametres }, source, attend: "le clip à prolonger n'est pas encore rendu" };
    return { fiche: { ...fiche, parametres, source: e.identifiant }, source, ...(e.etat === "prepare" ? { attend: "prepare" } : {}) };
  }
  return { fiche: { ...fiche, parametres }, source, attend: `« ${nomDuBloc(source)} » n'a encore rien rendu` };
}

/* ── Le film ───────────────────────────────────────────────────────────── */

/** Le meilleur rendu vidéo de chaque ligne : la finition avant la suite, la suite avant le brouillon. */
export function filmDe(t: TableauDTO): { plan: PlanTableauDTO; chemin: string }[] {
  return t.plans.filter((p) => !p.ecarte).flatMap((plan) => {
    const videos = t.blocs.filter((b) => b.plan === plan.id && b.choisi && genreDe(b.choisi) === "video");
    // Ce dont une autre vidéo est partie est dépassé : une suite recollée passe devant l'agrandissement de sa source.
    const bouts = videos.filter((b) => !videos.some((x) => x.source === b.id));
    const meilleur = ["finition", "suite", "video"].flatMap((c) => bouts.filter((b) => b.colonne === c).slice(-1))[0];
    return meilleur ? [{ plan, chemin: meilleur.choisi }] : [];
  });
}

/** Un texte devient un découpage : une phrase, un plan. Une phrase d'un ou deux mots rejoint la précédente, sauf si elle
 *  est seule sur sa ligne : aller à la ligne, c'est demander une coupe. */
export function phrases(texte: string): string[] {
  return texte.split(/\n+/).flatMap((ligne) => (ligne.replace(/\s+/g, " ").match(/[^.!?…]+[.!?…]+["»”]?|[^.!?…]+$/g) ?? [])
    .map((p) => p.trim()).filter(Boolean).reduce<string[]>((s, p) => {
      if (s.length && p.split(" ").length < 3) s[s.length - 1] += ` ${p}`; else s.push(p);
      return s;
    }, []));
}
export const titreDePhrase = (p: string) => { const m = p.replace(/[«»"“”.,;:!?…]/g, "").trim().split(/\s+/).slice(0, 6).join(" "); return m.charAt(0).toUpperCase() + m.slice(1); };

export function decouper(t: TableauDTO, texte: string): TableauDTO {
  return phrases(texte).reduce((s, p) => {
    const [avecPlan, plan] = ajouterPlan(s, titreDePhrase(p), p);
    const [fini, bloc] = ajouterBloc(avecPlan, OUTILS.find((o) => o.id === "cle")!, undefined, plan.id);
    return modifierBloc(fini, bloc.id, { fiche: { ...bloc.fiche, consigne: p } });
  }, t);
}

export const sansRien = (t: TableauDTO) => !t.plans.length && !t.bibliotheque.length;
