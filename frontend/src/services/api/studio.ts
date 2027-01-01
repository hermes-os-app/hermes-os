import type { SystemHealth, SystemStatistics } from "@/types/hermes";
import { API_BASE, fetchJSON, normaliseStatus } from "./base";
import { refusDe } from "../erreur-api";
import type { CatalogueVoixDTO, DiagnosticMoteurDTO, InstallationMoteurDTO, MesureLaboDTO, ProfilVocalDTO, ReglagesContexteDTO, ReglagesMoteursDTO, RegleProDTO, SynthesePortee, TacheVoixDTO, VoicePreferences, VoiceState } from "./systeme";
import { ErreurVoix, appelVoix, jsonVoix } from "./systeme";
import type { RootHealthWire, SystemHealthWire } from "./base";

// ── Studio (HOS-190) ─────────────────────────────────────────
/** Ce que `GET /studio/state` rend.
 *
 *  `attention_sub_quadratique` mérite d'être affiché et pas seulement
 *  vérifié : sans ce drapeau, un rendu à 16 384 jetons réclame 20,16 Gio
 *  sur une carte de 15,98 et met 3 226 ms au lieu de 187. Il aboutit —
 *  c'est bien le problème. */
export interface ModeleUniqueDTO { modele: string; servable: boolean; candidats: string[] }

export interface StudioStateDTO {
  joignable: boolean;
  /** Lancé, il charge ses nœuds : ni arrêté, ni prêt. */
  demarre?: boolean;
  version: string;
  vram_totale: number;
  vram_libre: number;
  attention_sub_quadratique: boolean;
  detail: string;
  file: { en_cours: number; en_attente: number };
  /** Issue du dernier rendu soumis, null si aucun depuis le démarrage du backend. */
  dernier_rendu?: { prompt_id: string; etat: "en_cours" | "reussi" | "echec"; erreur: string } | null;
}

export interface StudioModelsDTO {
  diffusion: string[];
  encodeurs: string[];
  vae: string[];
  /** Les modèles d'image sont des *checkpoints*, pas des `unet`. Sans
   *  cette liste, SDXL — installé et mesuré — n'apparaissait nulle part
   *  dans l'écran, et l'on pouvait croire qu'il n'était pas là. */
  checkpoints: string[];
}

/** Ce que le Studio Center sait composer.
 *
 *  Un gabarit est un graphe figé qu'on remplit avec des paramètres
 *  explicites : rien n'y est inféré. Le catalogue vient du backend
 *  plutôt que d'être recopié ici — deux listes du même fait finissent
 *  par diverger, et c'est celle qu'on ne regarde pas qui se trompe. */
export interface GabaritDTO {
  titre: string;
  moteur: string;
  sortie: "image" | "video";
  note: string;
  parametres: string[];
  /** Les formats que ce moteur sait rendre. SDXL s'effondre loin de ses
   *  compartiments d'entraînement, LTX déborde au-delà de 0,9 Mpx : une
   *  liste commune laissait choisir un format ruineux sans rien dire. */
  formats: string[];
}

export type GenreReglage =
  | "texte" | "entier" | "decimal" | "choix" | "booleen" | "image" | "images" | "audio" | "video" | "loras";

export interface LoraDTO { nom: string; force: number }

/** Un réglage d'un workflow : son défaut, et ce qu'il faut pour le dessiner (`backend/studio/reglages.py`). */
export interface ParametreWorkflowDTO {
  defaut: string | number | boolean | null | string[] | LoraDTO[];
  requis: boolean;
  libelle?: string;
  genre?: GenreReglage;
  groupe?: "essentiel" | "avance";
  aide?: string;
  mini?: number;
  maxi?: number;
  pas?: number;
  choix?: string[];
}

/** Un workflow ComfyUI du Studio (`backend/studio/workflows/`, 2026-11-13). Le fichier est la source ; `pret` dit si
 *  ses modèles sont sur le disque (`null` : installation de ComfyUI inconnue, rien vérifié). */
export interface WorkflowDTO {
  titre: string;
  moteur: string;
  sortie: "image" | "video";
  note: string;
  parametres: Record<string, ParametreWorkflowDTO>;
  formats: string[];
  manquants: string[];
  pret: boolean | null;
  /** Le nœud du canevas où il se règle. */
  etape?: "cle" | "brouillon" | "agrandir" | "visages" | "krea" | "image_agrandie";
  /** Durée relevée à l'installation, et médiane des derniers rendus dès qu'il y en a. */
  minutes?: number;
  minutes_mesurees?: number | null;
  tailles?: { libelle: string; largeur: number; hauteur: number }[];
  /** Des modèles à départager, chacun avec ses réglages. Le premier est celui du workflow : aucune valeur. */
  variantes?: { libelle: string; note: string; valeurs: Record<string, string | number> }[];
  /** Le réglage qu'un plan enchaîné reçoit du précédent, et ce qu'il en reçoit. */
  enchaine?: [string, "image" | "video"] | null;
}

export type GenreMedia = "video" | "image" | "audio";

/** Les réglages qui ont fait un rendu du Studio, pour les reprendre. */
export interface RecetteDTO {
  identifiant: string;
  workflow: string;
  consigne: string;
  parametres: Record<string, unknown>;
  jeton: string;
  duree_s: number;
}

export interface RushDTO {
  chemin: string;
  absolu: string;
  genre: GenreMedia;
  octets: number;
  modifie: number;
  /** Le projet du rush (`Projets/<projet>/…`), vide hors projet. */
  projet?: string;
  /** Le nom de son plan, de son personnage ou de son décor sur le canevas, s'il y est posé. */
  plan?: string;
  recette?: RecetteDTO;
}

export interface SonCandidatDTO { path: string; name: string; z: number; verdict: string; sounds_most_like?: string; source: string }
/** Une réplique posée sous un plan (1 pour le premier), ou à un instant du montage sans `plan`. */
export interface RepliquePosee { chemin: string; plan?: number; debut_s: number }
export interface BruitagePose { chemin: string; debut_s: number; volume: number }
export type VerdictControle = "ok" | "reserve" | "refaire";
export interface ControleDTO {
  success: boolean; error?: string; planche?: string; images?: number; pas?: number; questions?: string[];
  verdict?: VerdictControle | "absent"; note?: string; intention?: string;
}
/** `modifie` et `apercu` : le dernier rendu visible du projet (absents d'un serveur plus ancien, vides s'il n'a rien rendu). */
export interface ProjetDTO { nom: string; fichiers: number; modifie?: number | null; apercu?: string | null; /** Plans du film, et ceux qui ont une vidéo. */ plans?: number; prets?: number }


/** Un plan tel que `POST /studio/night` le reçoit. */
export interface PlanSoumisDTO {
  identifiant: string;
  consigne: string;
  gabarit: string;
  parametres: Record<string, unknown>;
  depend_de?: string;
  minutes?: number;
  /** La durée attendue : c'est elle que la file compare à l'échéance du briefing, pas le temps maximal. */
  minutes_prevues?: number;
  /** Le rendu part sur Telegram dès qu'il est fini (fichier natif, 50 Mo au plus). */
  envoyer?: boolean;
  /** Rangé dans `Projets/<projet>/<type>/` ; sans projet, dans `Studio-sans-projet/<type>/`. */
  projet?: string;
}

export interface StudioGabaritsDTO {
  gabarits: Record<string, GabaritDTO & { manquants?: string[]; pret?: boolean | null }>;
  workflows?: Record<string, WorkflowDTO>;
  formats: Record<string, { largeur: number; hauteur: number }>;
  /** La contrainte de longueur de LTX (`8k + 1`), servie par le backend
   *  plutôt que recopiée ici : c'est elle qui permet au formulaire de
   *  proposer une durée en secondes tout en n'envoyant que des longueurs
   *  que le modèle accepte (HOS-199). */
  images?: { pas: number; max: number };
  /** Le coût de calcul, ajusté sur les trois rendus réellement chronométrés
   *  (`docs/STUDIO.md`). L'ancienne règle « 5 min par seconde de
   *  vidéo » ne valait que pour le format vertical dont elle était tirée :
   *  elle surestimait de 144 % en 768×432 et de 260 % en 512×288. */
  cout?: { fixe_s: number; par_mpx_image_s: number };
}

/** `mesure: false` n'est pas « zéro octet » : c'est « le compteur n'a rien
 *  rendu ». L'écran doit écrire « non mesuré », jamais « 0 Gio ». */
export interface StudioVramDTO {
  mesure: boolean;
  pid?: number;
  octets?: number;
  raison?: string;
}

/** Un plan de la file de nuit, tel que le journal le consigne.
 *
 *  `etat` porte sept valeurs et non deux, parce que « terminé » et
 *  « réussi » ne sont pas la même chose ici. Un plan `indetermine` a bien
 *  produit un fichier : c'est la relecture qui n'a pas pu se faire. Le
 *  compter comme retenu serait le `success: true` au-dessus d'un
 *  workspace vide que ce dépôt a déjà payé cinq fois. */
export type EtatPlanNuit =
  | "en_attente" | "en_cours" | "rendu" | "retenu" | "rejete"
  | "indetermine" | "echoue" | "abandonne";

export interface PlanNuitDTO {
  identifiant: string;
  consigne: string;
  etat: EtatPlanNuit;
  fichiers: string[];
  duree_s: number;
  pic_vram_octets: number;
  confiance: number;
  defauts: string[];
  raison: string;
  gabarit?: string;
  depend_de?: string;
  debut?: number;
}

/** Ce que ComfyUI dit du rendu qu'il exécute ; `{}` tant que rien n'a tourné. */
export interface ProgressionDTO {
  prompt_id?: string; depuis?: number; noeud?: string | null; classe?: string | null;
  pas?: number; pas_total?: number; noeuds_faits?: number; noeuds_total?: number; fini?: boolean;
}

export interface RapportNuitDTO {
  debut: number;
  fin: number;
  duree_s: number;
  arret_anticipe: string;
  compte: Record<string, number>;
  plans: PlanNuitDTO[];
}

/** Ce que `POST /studio/narrate` rend — même forme que l'outil MCP
 *  `studio_narrate`, parce que c'est la même fonction en dessous
 *  (HOS-196). `reussi` par réplique et non un seul booléen global : une
 *  narration de cinq répliques où la troisième échoue doit le montrer,
 *  pas se réduire à un échec ou un succès binaire. */
export interface SegmentNarreDTO {
  id: string;
  reussi: boolean;
  chemin: string;
  duree_s: number;
  erreur: string;
  /** Chaque prise, ce que Whisper y a réentendu et son débit (syllabes/s). */
  prises?: { sortie: string; graine: number; duree_s: number; entendu?: string; juste?: boolean; debit?: number; retenue?: boolean; coupee?: boolean }[];
}

export interface NarrationDTO {
  success: boolean;
  appareil: string;
  charge_s: number;
  erreur: string;
  dossier: string;
  /** Les répliques bout à bout, à cocher pour le montage (une seule voix par montage). */
  complete?: string | null;
  segments: SegmentNarreDTO[];
  raison?: string;
  error?: string;
}

/** Ce que le decodeur a reellement mesure sur cette machine (HOS-210).
 *
 *  La table des paliers vit dans le code et s'est revelee fausse deux
 *  fois. Une mesure prise ici prime sur elle — et l'ecran doit pouvoir
 *  dire laquelle des deux il affiche. */
export interface CalibrationDTO {
  mesures: Record<string, { tuile: number; mesure_le?: string; secondes?: number }>;
  compte: number;
  paliers: { volume_max: number; tuile: number }[];
}

/** Un rendu se nomme par son chemin, un fichier de l'entrée de ComfyUI par son seul nom. */
const adresseMedia = (valeur: string) =>
  `${/^(\/|[A-Za-z]:[\\/])/.test(valeur) ? "chemin" : "entree"}=${encodeURIComponent(valeur)}`;

export type NomCarnet = "prereglages" | "sequence" | "notifications";
export interface CoupeDTO { debut_s: number; fin_s: number }

/** Une étape d'un plan, ou une fiche de la bibliothèque : ses réglages, et les rendus qu'elle a donnés. */
export interface FicheRendueDTO {
  id: string;
  workflow: string;
  fiche: { nom: string; consigne: string; parametres: Record<string, unknown>; source: string; minutes: string };
  /** Les identifiants soumis à la file ; le serveur en déduit `fichiers`. */
  rendus: string[];
  fichiers: string[];
  /** Celui des `fichiers` qui sert à la suite et au montage. */
  choisi: string;
}
export interface BlocDTO extends FicheRendueDTO {
  plan: string;
  colonne: "image" | "video" | "suite" | "finition";
  /** Le bloc dont celui-ci part. */
  source: string;
  raccord_vu?: boolean;
}
export interface EntreeBibliothequeDTO extends FicheRendueDTO { genre: "personnage" | "decor" | "accessoire"; nom: string }
export interface PlanTableauDTO {
  id: string; nom: string; texte?: string;
  /** Une autre ouverture du même Short, et si elle reste hors du film. */
  variante_de?: string; ecarte?: boolean;
}
export interface FideliteDTO {
  fait: boolean; quand?: number; planches?: string[];
  ecarts?: { image: number; sujet: "visage" | "costume" | "accessoire"; personnage: string; attendu: string; vu: string }[];
}
export interface ResultatDTO {
  cle: string; source: string; titre: string; vues: number; retention: number | null; vus_pas_passes: number | null; abonnes: number | null;
  duree_s: number | null; publie: string; projet: string; accroche: string;
}
export interface ResultatsDTO { le: number | null; videos: ResultatDTO[]; reperes: Record<string, { vues: number; retention?: number }>; mini: number }
export interface PlanMonteDTO { cle: string; nom: string; chemin: string; duree_s: number; debut_s: number; fin_s: number; fondu_s: number }
export interface RepliqueMonteeDTO { id: string; chemin: string; duree_s: number; texte: string; plan: string; debut_s: number }
export interface MontageDTO {
  plans: PlanMonteDTO[];
  /** Les fichiers retirés du montage à la main : ils n'y reviennent pas seuls. */
  retires?: string[];
  repliques: RepliqueMonteeDTO[];
  bruitages: (BruitagePose & { duree_s?: number })[];
  voix: string; ambiance: string;
  reglages: {
    sortie: string; fps: string; sous_titres: string; son_des_plans: boolean; normaliser: boolean;
    volume_ambiance: number; volume_plans: number;
  };
}
export interface VersionMontageDTO {
  id: string; nom: string; le: number; chemin: string; duree_s: number;
  lufs?: number | null; crete_dbtp?: number | null; avertissements?: string[]; montage: MontageDTO;
}
export interface TableauDTO {
  revision: number;
  plans: PlanTableauDTO[];
  blocs: BlocDTO[];
  bibliotheque: EntreeBibliothequeDTO[];
  montage: MontageDTO | null;
  /** Le parcours « Nouveau Short », quand ce projet en suit un. */
  parcours?: { valides: string[] } | null;
  versions: VersionMontageDTO[];
}
export interface ElementCorbeilleDTO {
  jeton: string; le: number; nom: string; absolu: string; projet: string; octets: number; jours_restants: number;
}
export interface PropositionDTO {
  id: string; titre: string; texte: string; coupes: CoupeDTO[]; fondus: number[]; duree_s: number; avant_s: number;
}
export interface BoutCameraDTO { distance: number; angle: number; hauteur: number; vise: number; pan: number }
export interface MouvementCameraDTO { id: string; titre: string; depart: BoutCameraDTO; arrivee: BoutCameraDTO; suivre: boolean; consigne: string }
export interface DemandeCameraDTO {
  lieu: string; projet: string; mouvement: string; depart: BoutCameraDTO; arrivee: BoutCameraDTO; suivre: boolean; focale: number;
  secondes: number; largeur: number; hauteur: number;
  personnages: { x: number; y: number; vers_x: number; vers_y: number }[];
  vue?: "dessus"; centre_x?: number; centre_y?: number; cote?: number;
}
export interface ConstatsCameraDTO {
  success: boolean; error?: string; avis?: string[]; images?: number; secondes?: number; trajet?: [number, number, number][];
}

/* ── Le Studio assisté (2026-12-23) : `backend/studio/routes_assistant.py` ─────────────────────────────────────────── */

/** Une action proposée par la conversation. Elle ne s'applique que sur un clic, par l'écran, avec « Annuler ». */
export interface ActionStudioDTO {
  id: string; type: "consigne" | "reglage" | "plan" | "fiche" | "rendu"; etat: "proposee" | "appliquee" | "ecartee";
  titre: string; raison: string; avant: string; apres: string;
  bloc?: string; plan?: string; workflow?: string;
  /** Réglage : ce qui sera posé. */
  reglages?: Record<string, unknown>;
  /** Fiche neuve : personnage, décor ou accessoire. */
  genre?: EntreeBibliothequeDTO["genre"];
  /** Plan neuf. */
  nom?: string; texte?: string; consigne?: string; apres_plan?: string;
  /** Consigne : ce que la méthode y reprend encore. */
  ecarts?: { titre: string; mots: string; explication: string }[];
  minutes?: number | null;
}
export interface MessageStudioDTO {
  id: string; role: "moi" | "studio"; quand: number; texte: string; erreur?: string; modele?: string;
  actions?: ActionStudioDTO[];
  /** Les actions que le serveur a refusées, et pourquoi. */
  refus?: string[];
}
/** Une règle de la méthode, cochée d'après la fiche. `correction` : une valeur à poser, ou une demande à faire réécrire. */
export interface RegleDTO {
  id: string; titre: string; etat: "ok" | "a_revoir"; mots: string; explication: string; source: string;
  correction: { libelle: string; champ?: string; valeur?: unknown; demande?: string } | null;
}
export interface AppriDTO {
  type: string; libelle: string; gardes: number; refuses: number;
  reglages: { nom: string; libelle: string; valeur: unknown; gardes: number; refuses: number }[];
  raisons: { identifiant: string; verdict: VerdictControle; note: string }[];
}
/** Un instant à regarder : un avertissement, jamais un verdict. */
export interface DefautDTO { id: string; titre: string; texte: string; debut_s: number | null; fin_s: number | null; vignette?: string }
export interface DefautsDTO {
  success: boolean; error?: string; defauts?: DefautDTO[]; de_plus?: number; images?: number; duree_s?: number; coupes_s?: number[];
  mesures?: Record<string, string>; non_mesure?: string[];
}
export interface NuitResumeeDTO {
  success: boolean; error?: string; depuis: number; minutes: number; texte: string;
  finis: { identifiant: string; projet: string; workflow: string; titre: string; fichier: string; duree_s: number; le: number; verdict: string; a_regarder: number | null }[];
  echecs: { identifiant: string; projet: string; workflow: string; etat: string; raison: string }[];
}
export interface PublicationDTO {
  success: boolean; error?: string; titre?: string; legende?: string; mots_cles?: string[]; date?: string; couverture?: string; couverture_s?: number | null;
  prete?: boolean;
  /** `ok` vide : le Studio ne peut pas le vérifier, c'est un geste à faire. */
  points?: { id: string; titre: string; ok: boolean | null; texte: string }[];
}
export type FormatFilm = "9:16" | "16:9" | "1:1";
export interface CadrageDTO { chemin: string; largeur: number; hauteur: number; position: number; garde: number; sens: "horizontal" | "vertical" }

const poster = <T,>(url: string, corps: unknown) => fetchJSON<T>(url, { method: "POST", body: JSON.stringify(corps) });

/** « - » : les rendus sans projet. */
const dossier = (projet: string) => encodeURIComponent(projet || "-");

/** Un plan décortiqué (tools/decortiqueur, 2026-12-20) : mesures processeur, puis description et mesures sur la carte. */
export interface PlanDecortiqueDTO {
  plan: number; debut: number; fin: number; duree: number; camera: string; action: string; flash: boolean; planche: string;
  camera_par_tiers?: string[]; paroles?: string[]; cadrage?: string; angle?: string; deroule?: string; effets?: string;
  lumiere?: string; plus_haut?: string; trajectoires?: Record<string, string>;
}
export interface AnalyseDTO {
  nom: string; dossier: string; phase?: "file" | "processeur" | "attente_carte" | "carte" | "fini" | "echec";
  erreur?: string; video?: string; plans: PlanDecortiqueDTO[]; fiches: boolean;
}

export const studioClient = {
  decortiquer: (corps: { projet: string; chemin?: string; url?: string; debut?: number; fin?: number | null; vision?: boolean; personnages?: string }) =>
    poster<{ success: boolean; dossier?: string; error?: string }>("/studio/decortiquer", corps),
  analyses: (projet: string) => fetchJSON<{ analyses: AnalyseDTO[] }>(`/studio/decortiquer?projet=${encodeURIComponent(projet)}`),
  // ── Le canevas (2026-12-16) : `projet` vide pour les rendus sans projet.
  tableau: (projet: string) => fetchJSON<TableauDTO>(`/studio/board/${dossier(projet)}`),
  ecrireTableau: (projet: string, tableau: TableauDTO) =>
    fetchJSON<{ success: boolean; revision?: number; raison?: string; error?: string }>(`/studio/board/${dossier(projet)}`, {
      method: "PUT", body: JSON.stringify({ tableau, revision: tableau.revision }),
    }),
  /** Placer les rendus du projet qui ne sont pas encore sur le canevas, chacun derrière ce dont il part. */
  rangerTableau: (projet: string) =>
    poster<{ success: boolean; ajoutes?: number; tableau?: TableauDTO; error?: string }>(`/studio/board/${dossier(projet)}/arrange`, {}),
  renommerRush: (chemin: string, nom: string) =>
    poster<{ success: boolean; chemin?: string; error?: string }>("/studio/outputs/rename", { chemin, nom }),
  jeterRushes: (chemins: string[]) =>
    poster<{ success: boolean; jetons: string[]; refus: string[]; error?: string }>("/studio/outputs/trash", { chemins }),
  corbeille: () => fetchJSON<{ elements: ElementCorbeilleDTO[]; octets: number; jours: number }>("/studio/trash"),
  reprendreRushes: (jetons: string[]) => poster<{ success: boolean; repris: string[]; error?: string }>("/studio/trash/restore", { jetons }),
  /** Suppression définitive : l'écran la confirme toujours. */
  viderCorbeille: (jetons: string[]) => poster<{ success: boolean; octets?: number; error?: string }>("/studio/trash/empty", { jetons }),
  camera: (projet: string) =>
    fetchJSON<{ disponible: boolean; lieux: { nom: string; chemin: string; projet: string }[]; mouvements: MouvementCameraDTO[] }>(
      `/studio/camera?projet=${encodeURIComponent(projet)}`),
  apercuCamera: (d: DemandeCameraDTO) =>
    poster<ConstatsCameraDTO & { vues?: string[]; centre_x?: number; centre_y?: number; cote?: number }>("/studio/camera/preview", d),
  rendreCamera: (d: DemandeCameraDTO) => poster<ConstatsCameraDTO & { chemin?: string; consigne?: string }>("/studio/camera/render", d),
  dureesMontage: (chemins: string[]) => poster<{ durees: Record<string, number> }>("/studio/montage/durations", { chemins }),
  proposerMontage: (corps: { plans: string[]; noms: string[]; coupes: CoupeDTO[]; fondus: number[]; repliques: RepliquePosee[]; voix: string; musique: string }) =>
    poster<{ success: boolean; propositions?: PropositionDTO[]; error?: string }>("/studio/montage/propose", corps),
  /** La couverture et la légende, posées à côté d'un montage exporté. */
  publierMontage: (chemin: string, legende: string, couverture_s: number) =>
    poster<{ success: boolean; couverture?: string; legende?: string; error?: string }>("/studio/montage/publish", { chemin, legende, couverture_s }),
  departDeNuit: () => fetchJSON<{ prevu: { a: number; erreur: string; plans: string[] } | null }>("/studio/night/schedule"),
  programmerNuit: (plans: PlanSoumisDTO[], a: number) =>
    poster<{ success: boolean; error?: string }>("/studio/night/schedule", { plans, a }),
  annulerDepart: () => poster<{ success: boolean; plans: PlanSoumisDTO[] }>("/studio/night/schedule/cancel", {}),
  state: () => fetchJSON<StudioStateDTO>("/studio/state"),
  night: () => fetchJSON<{
    en_cours: boolean; rapport: RapportNuitDTO | null; raison?: string;
    /** Par identifiant : le projet et le nom de plan du rendu. La file est commune à tous les projets. */
    situations?: Record<string, { projet: string; plan: string }>;
  }>("/studio/night"),
  models: () => fetchJSON<StudioModelsDTO>("/studio/models"),
  vram: () => fetchJSON<StudioVramDTO>("/studio/vram"),
  queue: () => fetchJSON<{ joignable: boolean; en_cours: number; en_attente: number }>(
    "/studio/queue"),
  render: (graphe: Record<string, unknown>, besoin_octets?: number) =>
    fetchJSON<{
      success: boolean; prompt_id?: string; error?: string; raison?: string;
      modeles_decharges?: string[]; vram_liberee_octets?: number;
    }>("/studio/render", {
      method: "POST",
      body: JSON.stringify({ graphe, ...(besoin_octets ? { besoin_octets } : {}) }),
    }),
  templates: () => fetchJSON<StudioGabaritsDTO>("/studio/templates"),
  /** La table mesuree, et les paliers de repli. */
  calibration: () => fetchJSON<CalibrationDTO>("/studio/calibration"),
  /** Mesurer la plus grande tuile qui decode ce plan d'un seul bloc.
   *  Decode un latent vide, en partant du palier ecrit dans le code :
   *  un a trois essais, contre un rendu entier pour decouvrir l'echec
   *  apres la diffusion. */
  calibrer: (largeur: number, hauteur: number, images: number, moteur: "h3" | "ltx" = "h3", refaire = false) =>
    fetchJSON<{ success: boolean; tuile?: number; deja_mesure?: boolean;
                mesure_le?: string; secondes?: number; error?: string;
                raison?: string;
                tentatives?: { tuile: number; verdict: string; secondes: number }[] }>(
      "/studio/calibration", {
        method: "POST",
        body: JSON.stringify({ largeur, hauteur, images, moteur, refaire }),
      }),
  /** Une consigne détaillée proposée pour la phrase de l'opérateur (rôle vision). Rien n'est soumis. */
  enrich: (phrase: string, corps: {
    sortie: "image" | "video"; images: string[]; secondes?: number; gabarit: string; rapport: string; premiere: boolean;
    /** 2026-12-13 : continuation, caméra Blender, dernière image et pose, pour que le réécrivain sache leur rôle. */
    suite_s?: number; camera?: boolean; derniere?: boolean; pose?: boolean;
  }) =>
    fetchJSON<{ success: boolean; consigne: string; modele: string; error: string }>("/studio/enrich", {
      method: "POST", body: JSON.stringify({ phrase, ...corps }),
    }),
  /** Les écarts d'une consigne à la méthode H3. Rien n'est corrigé ni bloqué. */
  controler: (consigne: string, gabarit: string, references: number) =>
    fetchJSON<{ constats: { mots: string; conseil: string }[] }>("/studio/check", {
      method: "POST", body: JSON.stringify({ consigne, gabarit, references }),
    }),
  /** Ajouter des plans à la file, ou en ouvrir une si aucune ne tourne. Rend la main aussitôt. */
  soumettre: (plans: PlanSoumisDTO[]) =>
    fetchJSON<{ success: boolean; plans?: number; error?: string; raison?: string }>("/studio/night", {
      method: "POST", body: JSON.stringify({ plans, ajouter: true }),
    }),
  retirerDeLaFile: (identifiant: string) =>
    fetchJSON<{ success: boolean; error?: string }>("/studio/night/cancel", {
      method: "POST", body: JSON.stringify({ identifiant }),
    }),
  /** Remettre dans la file un plan échoué, avec ceux qui l'attendaient ; les réglages viennent du journal. */
  relancerPlan: (identifiant: string) =>
    fetchJSON<{ success: boolean; error?: string; identifiants?: string[] }>("/studio/night/retry", {
      method: "POST", body: JSON.stringify({ identifiant }),
    }),
  /** Redémarrer ComfyUI ; refusé avec `raison: "rendu_en_cours"` tant que `forcer` n'est pas donné. Prend ~25 s. */
  redemarrerComfyUI: (forcer: boolean) =>
    fetchJSON<{ success: boolean; raison?: string; error?: string; vram_avant?: number | null; vram_apres?: number | null }>("/studio/comfyui/restart", {
      method: "POST", body: JSON.stringify({ forcer }),
    }),
  /** Ce qu'il vaut mieux savoir avant de lancer : durée de la vidéo de référence, visages à corriger. */
  avis: (workflow: string, parametres: Record<string, unknown>) =>
    fetchJSON<{ avis: { niveau: "info" | "attention"; texte: string }[] }>("/studio/advice", {
      method: "POST", body: JSON.stringify({ workflow, parametres }),
    }),
  /** Arrêter la file de nuit : plus aucun plan ne part, le rendu en cours est coupé. */
  arreterNuit: () =>
    fetchJSON<{ success: boolean; error?: string; raison?: string }>("/studio/night/stop", { method: "POST" }),
  /** Un rendu chez l'opérateur, en fichier natif, par le bot du briefing ; au-delà de 50 Mo, rien ne part. */
  recollerContinuation: (corps: { source: string; suite: string; recouvrement: number; debut_s?: number; fin_s?: number; seulement_nouveau?: boolean; taille?: "clip" | "suite" }) =>
    fetchJSON<{ success: boolean; error?: string; chemin?: string; raccord_s?: number; raccord_image?: number; agrandi?: boolean }>(
      "/studio/continuation/stitch", { method: "POST", body: JSON.stringify(corps) }),
  progression: () => fetchJSON<ProgressionDTO>("/studio/progress"),
  /** Le lecteur du bureau (omaview), sur la machine du backend : l'ordinateur, pas le téléphone. */
  ouvrirDansLeLecteur: (chemin: string) =>
    fetchJSON<{ ouvert: boolean; raison?: string }>("/studio/open", { method: "POST", body: JSON.stringify({ chemin }) }),
  telegram: (chemin: string) =>
    fetchJSON<{ envoye: boolean; raison?: string; trop_gros?: boolean }>("/studio/telegram", {
      method: "POST", body: JSON.stringify({ chemin }),
    }),
  /** `projet` : un nom, `-` pour les rendus sans projet, vide pour tout. `dossier` : un dossier racine entier (Essais, Archives…). */
  outputs: (genre: GenreMedia | "" = "", cherche = "", limite = 40, projet = "", dossier = "") =>
    fetchJSON<{ racine: string; fichiers: RushDTO[]; total?: number; error?: string }>(
      `/studio/outputs?genre=${genre}&limite=${limite}&cherche=${encodeURIComponent(cherche)}&projet=${encodeURIComponent(projet)}&dossier=${encodeURIComponent(dossier)}`),
  projets: () => fetchJSON<{ projets: ProjetDTO[]; types: string[] }>("/studio/projects"),
  creerProjet: (nom: string) =>
    fetchJSON<{ success: boolean; nom?: string; error?: string }>("/studio/projects", { method: "POST", body: JSON.stringify({ nom }) }),
  /** Renomme le dossier et suit les chemins des recettes. */
  renommerProjet: (ancien: string, nouveau: string) =>
    fetchJSON<{ success: boolean; nom?: string; error?: string }>("/studio/projects/rename", {
      method: "POST", body: JSON.stringify({ ancien, nouveau }),
    }),
  /** Ranger un rush ailleurs ; sa jumelle muette, sa vignette et sa recette suivent. */
  deplacerRush: (chemin: string, projet: string, type = "") =>
    fetchJSON<{ success: boolean; chemins?: string[]; error?: string }>("/studio/outputs/move", {
      method: "POST", body: JSON.stringify({ chemin, projet, type }),
    }),
  /** Les fichiers déjà dans l'entrée de ComfyUI : fiches, décors, voix des scènes précédentes. */
  inputs: (genre: GenreMedia, cherche = "", limite = 60) =>
    fetchJSON<{ fichiers: { nom: string; genre: GenreMedia; modifie: number }[]; error?: string }>(
      `/studio/inputs?genre=${genre}&limite=${limite}&cherche=${encodeURIComponent(cherche)}`),
  /** Préréglages et séquence : gardés par le serveur, donc les mêmes au téléphone et à l'ordinateur. */
  lireCarnet: <T,>(nom: NomCarnet) => fetchJSON<{ valeur: T }>(`/studio/store/${nom}`),
  ecrireCarnet: (nom: NomCarnet, valeur: unknown) =>
    fetchJSON<{ success: boolean; error?: string }>(`/studio/store/${nom}`, {
      method: "PUT", body: JSON.stringify({ valeur }),
    }),
  /** Déposer une image, une voix ou un clip dans l'entrée de ComfyUI, par le backend : ComfyUI peut être arrêté. */
  upload: async (fichier: File) => {
    const corps = new FormData();
    corps.append("fichier", fichier);
    const res = await fetch(`${API_BASE}/studio/upload`, { method: "POST", body: corps });
    if (!res.ok) throw await refusDe(res);
    return res.json() as Promise<{ success: boolean; nom?: string; error?: string }>;
  },
  /** L'adresse d'un rendu pour une balise `<video>`/`<img>` : servi par le backend, jamais hors des générations. */
  fichierUrl: (valeur: string) => `${API_BASE}/studio/file?${adresseMedia(valeur)}`,
  /** Ce que lit l'écran : une copie légère des vidéos trop lourdes pour le lecteur, l'original sinon. */
  apercuUrl: (valeur: string) => `${API_BASE}/studio/preview?${adresseMedia(valeur)}`,
  vignetteUrl: (valeur: string) => `${API_BASE}/studio/thumb?${adresseMedia(valeur)}`,
  /** Le son d'une action : banque locale, puis Openverse CC0, puis earshot, classés à l'écoute (montage-video §5). */
  trouverSon: (description: string, categorie: string, en_ligne: boolean, fabriquer: boolean, toujours_en_ligne = false) =>
    fetchJSON<{ success: boolean; error?: string; etapes?: string[]; candidats?: SonCandidatDTO[] }>("/studio/sounds/find", {
      method: "POST", body: JSON.stringify({ description, categorie, en_ligne, fabriquer, toujours_en_ligne }),
    }),
  /** La conversation du projet ouvert. Un message, une réponse, des actions proposées ; rien n'est appliqué ici. */
  conversation: (projet: string) => fetchJSON<{ messages: MessageStudioDTO[] }>(`/studio/chat/${dossier(projet)}`),
  demander: (projet: string, texte: string, bloc: string) =>
    poster<{ success: boolean; error?: string; messages?: MessageStudioDTO[] }>(`/studio/chat/${dossier(projet)}`, { texte, bloc }),
  marquerAction: (projet: string, message: string, action: string, etat: "appliquee" | "ecartee") =>
    poster<{ success: boolean; error?: string }>(`/studio/chat/${dossier(projet)}/action`, { message, action, etat }),
  effacerConversation: (projet: string) => poster<{ success: boolean; error?: string }>(`/studio/chat/${dossier(projet)}/clear`, {}),
  /** La méthode cochée d'après la fiche, et ce que les verdicts ont appris. Ne bloque jamais. */
  methode: (corps: { gabarit: string; consigne: string; parametres: Record<string, unknown>; references: number; projet: string; genre?: string }) =>
    poster<{ success: boolean; error?: string; regles: RegleDTO[]; appris: AppriDTO | null }>("/studio/method", corps),
  verdict: (chemin: string) => fetchJSON<ControleDTO>(`/studio/verdict?chemin=${encodeURIComponent(chemin)}`),
  /** Les instants à regarder d'une vidéo ; `voisins` : les rendus des plans d'avant et d'après, pour le raccord. */
  defauts: (chemin: string, voisins: { avant?: { chemin: string; nom: string }; apres?: { chemin: string; nom: string } } = {}) => {
    const p = new URLSearchParams({ chemin });
    if (voisins.avant) { p.set("avant", voisins.avant.chemin); p.set("nom_avant", voisins.avant.nom); }
    if (voisins.apres) { p.set("apres", voisins.apres.chemin); p.set("nom_apres", voisins.apres.nom); }
    return fetchJSON<DefautsDTO>(`/studio/defects?${p.toString()}`);
  },
  /** Fabriquer en fond les vignettes qui manquent à ce projet. */
  preparerVignettes: (projet: string) => poster<{ success: boolean; manquantes?: number }>("/studio/thumbs/prepare", { projet }),
  nuitResumee: () => fetchJSON<NuitResumeeDTO>("/studio/morning"),
  plancheDeNuit: () => fetchJSON<{ success: boolean; planche?: string; error?: string }>("/studio/morning/sheet"),
  fidelite: (chemin: string) => fetchJSON<FideliteDTO>(`/studio/fidelity?chemin=${encodeURIComponent(chemin)}`),
  /** Un modèle compare le plan à ses planches : il prend la carte, donc sur un clic seulement. */
  comparerFidelite: (projet: string, chemin: string) =>
    poster<FideliteDTO & { success: boolean; error?: string }>("/studio/fidelity", { projet, chemin }),
  proposerAccroches: (texte: string, premiere: string) =>
    poster<{ success: boolean; accroches?: { texte: string; genre: string }[]; error?: string }>("/studio/hooks", { texte, premiere }),
  resultats: () => fetchJSON<ResultatsDTO>("/studio/results"),
  importerResultats: (source: string, contenu: string) =>
    poster<ResultatsDTO & { success: boolean; lues?: number; error?: string }>("/studio/results", { source, contenu }),
  exportsDuProjet: (projet: string) => fetchJSON<{ exports: string[] }>(`/studio/publication/exports?projet=${encodeURIComponent(projet)}`),
  publication: (chemin: string) => fetchJSON<PublicationDTO>(`/studio/publication?chemin=${encodeURIComponent(chemin)}`),
  /** Écrire le paquet à côté du film. Rien n'est publié. */
  preparerPublication: (corps: { chemin: string; titre: string; legende: string; mots_cles: string; date: string; couverture_s?: number }) =>
    poster<PublicationDTO>("/studio/publication", corps),
  proposerPublication: (projet: string, langue: string) =>
    poster<{ success: boolean; error?: string; titre?: string; legende?: string; mots_cles?: string[] }>("/studio/publication/propose", { projet, langue }),
  envoyerPublication: (chemin: string) =>
    poster<{ success: boolean; error?: string; envois?: { quoi: string; envoye: boolean; raison?: string }[] }>("/studio/publication/send", { chemin }),
  etudierCadrage: (plans: string[], format: FormatFilm) =>
    poster<{ success: boolean; error?: string; plans?: CadrageDTO[] }>("/studio/decline/study", { plans, format }),
  recadrer: (plans: { chemin: string; position: number }[], format: FormatFilm, projet: string) =>
    poster<{ success: boolean; error?: string; chemins?: string[] }>("/studio/decline/frame", { plans, format, projet }),
  traduireRepliques: (lignes: string[], langue: string, voix: string) =>
    poster<{ success: boolean; error?: string; lignes?: string[]; voix?: string }>("/studio/decline/translate", { lignes, langue, voix }),
  /** La planche de contrôle d'un rendu (porte 3) et son verdict. */
  controle: (chemin: string) => fetchJSON<ControleDTO>(`/studio/control?chemin=${encodeURIComponent(chemin)}`),
  ecrireVerdict: (chemin: string, verdict: VerdictControle, note: string, intention: string) =>
    fetchJSON<ControleDTO>("/studio/control", { method: "POST", body: JSON.stringify({ chemin, verdict, note, intention }) }),
  assemble: (plans: string[], sortie: string, reglages: {
    fps: number; echelle?: [number, number]; narration?: string; ambiance?: string; volume_ambiance?: number;
    son_des_plans?: boolean; volume_plans_sous_voix?: number; sous_titres?: boolean; langue?: string; normaliser?: boolean;
    bruitages?: BruitagePose[]; repliques?: RepliquePosee[]; projet?: string;
    /** La partie gardée de chaque plan (`null` : entier), et le fondu vers le suivant, en secondes. */
    coupes?: (CoupeDTO | null)[]; fondus?: number[];
  }) =>
    fetchJSON<{ success: boolean; chemin?: string; duree_s?: number; lufs?: number | null; crete_dbtp?: number | null;
      avertissements?: string[]; error?: string }>(
      "/studio/assemble", {
        method: "POST",
        body: JSON.stringify({ plans, sortie, ...reglages }),
      }),
  voix: () => fetchJSON<{ voix: { id: string; nom: string; langue: string }[]; defaut: string }>("/studio/voices"),
  narrate: (lignes: { id: string; texte: string }[], dossier?: string, voix?: string) =>
    fetchJSON<NarrationDTO>("/studio/narrate", {
      method: "POST",
      body: JSON.stringify({ lignes, ...(dossier ? { dossier } : {}), ...(voix ? { voix } : {}) }),
    }),
};

export const voiceClient = {
  /** POST /voice/speak — un WAV synthétisé par la voix locale.
   *
   *  Rend un `Blob` et non du JSON : `fetchJSON` ne convient pas ici, la
   *  réponse est de l'audio. Lève si le serveur n'a pas de voix locale,
   *  pour que l'appelant puisse retomber sur le navigateur au lieu de
   *  rester muet. */
  speak: async (texte: string, voix?: string, signal?: AbortSignal): Promise<Blob> => {
    const res = await fetch(`${API_BASE}/voice/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texte, ...(voix ? { voix } : {}) }),
      signal,
    });
    if (!res.ok) throw await refusDe(res);
    return res.blob();
  },

  /** Comme `speak`, avec ce que le serveur a **réellement** fait : la voix qui
   *  a parlé (`X-Hermes-Voix`), la langue prononcée, et tout repli avec sa
   *  raison. L'Assistant montre le chemin vocal utilisé, pas celui qu'il
   *  espérait. `signal` annule la requête : une synthèse devenue obsolète ne
   *  doit ni jouer ni occuper le serveur. */
  speakDetaille: async (texte: string, signal?: AbortSignal): Promise<SynthesePortee> => {
    const res = await fetch(`${API_BASE}/voice/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texte }),
      signal,
    });
    if (!res.ok) throw await refusDe(res);
    const lire = (nom: string) => {
      const brut = res.headers.get(nom) ?? "";
      try { return decodeURIComponent(brut); } catch { return brut; }
    };
    return {
      audio: await res.blob(),
      voix: lire("X-Hermes-Voix") || "serveur",
      langue: lire("X-Hermes-Langue"),
      repli: lire("X-Hermes-Repli"),
      langueRepli: lire("X-Hermes-Langue-Repli"),
    };
  },

  /** POST /voice/transcribe — le texte d'un audio téléversé.
   *
   *  `multipart/form-data` sans en-tête explicite : le navigateur doit
   *  poser lui-même la frontière du multipart, et la fixer à la main
   *  produit un corps que le serveur ne sait pas relire. */
  transcribe: async (audio: Blob, nom = "dictee.webm"): Promise<{ texte: string; fournisseur: string }> => {
    const corps = new FormData();
    corps.append("fichier", audio, nom);
    const res = await fetch(`${API_BASE}/voice/transcribe`, { method: "POST", body: corps });
    if (!res.ok) throw await refusDe(res);
    return res.json();
  },


  state: () => fetchJSON<VoiceState>("/voice/state"),

  prononciation: () => appelVoix<{ revision: number; regles: RegleProDTO[]; erreur?: string }>("/voice/prononciation"),
  enregistrerPrononciation: (regles: RegleProDTO[], revisionAttendue?: number) =>
    appelVoix<{ revision: number; regles: RegleProDTO[] }>("/voice/prononciation",
      jsonVoix("PUT", { regles, ...(revisionAttendue !== undefined ? { revision_attendue: revisionAttendue } : {}) })),
  contextes: () => appelVoix<{ noms: string[]; contextes: Record<string, ReglagesContexteDTO> }>("/voice/contextes"),
  enregistrerContextes: (contextes: Record<string, ReglagesContexteDTO>) =>
    appelVoix<{ contextes: Record<string, ReglagesContexteDTO> }>("/voice/contextes", jsonVoix("PUT", { contextes })),
  reglagesMoteurs: () => appelVoix<ReglagesMoteursDTO>("/voice/reglages-moteurs"),
  enregistrerReglagesMoteur: (moteur: string, valeurs: Record<string, number>) =>
    appelVoix<{ valeurs: Record<string, number> }>(`/voice/reglages-moteurs/${moteur}`, jsonVoix("PUT", { valeurs })),
  reinitialiserReglagesMoteur: (moteur: string) =>
    appelVoix<{ valeurs: Record<string, number> }>(`/voice/reglages-moteurs/${moteur}`, jsonVoix("PUT", { reinitialiser: true })),
  labo: (texte: string, a: { voix: string; debit: number }, b: { voix: string; debit: number }) =>
    appelVoix<{ a: MesureLaboDTO; b: MesureLaboDTO }>("/voice/labo", jsonVoix("POST", { texte, a, b })),
  diagnostic: (moteur: string) => appelVoix<DiagnosticMoteurDTO>(`/voice/diagnostics/${moteur}`),

  profils: () => appelVoix<{ profils: ProfilVocalDTO[] }>("/voice/profils"),
  creerProfil: (corps: { nom: string; origine: ProfilVocalDTO["origine"]; description?: string;
    consentement?: boolean; attestant?: string; voix_predefinie?: string }) =>
    appelVoix<{ profil: ProfilVocalDTO }>("/voice/profils", jsonVoix("POST", corps)),
  renommerProfil: (id: string, nom: string) =>
    appelVoix<{ profil: ProfilVocalDTO }>(`/voice/profils/${id}`, jsonVoix("PATCH", { nom })),
  profilParDefaut: (id: string) => appelVoix<{ profil: ProfilVocalDTO }>(`/voice/profils/${id}/defaut`, { method: "POST" }),
  dupliquerProfil: (id: string) => appelVoix<{ profil: ProfilVocalDTO }>(`/voice/profils/${id}/dupliquer`, jsonVoix("POST", {})),
  supprimerProfil: (id: string) => appelVoix<{ supprime: string }>(`/voice/profils/${id}`, { method: "DELETE" }),
  poserReference: (id: string, fichier: Blob, transcription: string) => {
    const corps = new FormData();
    corps.append("fichier", fichier, "reference.wav");
    corps.append("transcription", transcription);
    return appelVoix<{ profil: ProfilVocalDTO }>(`/voice/profils/${id}/reference`, { method: "POST", body: corps });
  },
  urlReference: (id: string) => `${API_BASE}/voice/profils/${id}/reference`,
  urlExport: (id: string) => `${API_BASE}/voice/profils/${id}/export`,
  importerProfil: (fichier: Blob) => {
    const corps = new FormData();
    corps.append("fichier", fichier, "profil.zip");
    return appelVoix<{ profil: ProfilVocalDTO }>("/voice/profils/import", { method: "POST", body: corps });
  },
  creerLaVoix: (id: string, texte: string) =>
    appelVoix<{ tache: TacheVoixDTO }>(`/voice/profils/${id}/creation`, jsonVoix("POST", { texte })),
  catalogue: () => appelVoix<CatalogueVoixDTO>("/voice/catalogue"),
  ajouterVoix: (langue: string, nom: string) => appelVoix<CatalogueVoixDTO>(`/voice/catalogue/${langue}/${nom}`, { method: "POST" }),
  retirerVoix: (langue: string, nom: string) => appelVoix<CatalogueVoixDTO>(`/voice/catalogue/${langue}/${nom}`, { method: "DELETE" }),
  installerLangue: (langue: string) => appelVoix<{ tache: TacheVoixDTO }>(`/voice/catalogue/${langue}/installation`, { method: "POST" }),
  ecouterVoix: async (langue: string, nom: string): Promise<Blob> => {
    const res = await fetch(`${API_BASE}/voice/catalogue/${langue}/${nom}/ecoute`, { method: "POST" });
    if (!res.ok) throw await refusDe(res);
    return res.blob();
  },
  preparerRendu: (id: string) =>
    appelVoix<{ tache: TacheVoixDTO }>(`/voice/profils/${id}/rendus/pocket_tts`, jsonVoix("POST", {})),
  tache: (id: string) => appelVoix<{ tache: TacheVoixDTO }>(`/voice/taches/${id}`),
  installation: (moteur: string) => appelVoix<InstallationMoteurDTO>(`/voice/moteurs/${moteur}/installation`),
  installer: (moteur: string, accepterNonEpingle: boolean) =>
    appelVoix<{ tache: TacheVoixDTO }>(`/voice/moteurs/${moteur}/installation`,
      jsonVoix("POST", { accepter_non_epingle: accepterNonEpingle })),
  annulerInstallation: (moteur: string) =>
    appelVoix<{ annulation_demandee: boolean }>(`/voice/moteurs/${moteur}/installation`, { method: "DELETE" }),
  /** L'adresse de l'écoute continue (WS /voice/ecoute, Voice 2.0) : trames
   *  PCM 16 kHz en entrée, événements de parole et transcriptions en
   *  sortie. */
  // Résolue contre l'origine de la page : depuis le 2026-09-30, API_BASE
  // est relatif (« /api/v1 »), et `replace(/^http/, "ws")` n'y trouve plus
  // de schéma à convertir.
  ecouteUrl: (mode: "mains_libres" | "appui" | "eveil") => {
    const url = new URL(`${API_BASE}/voice/ecoute?mode=${mode}`, window.location.href);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return url.toString();
  },
  /** PUT /voice/preferences — **fusion partielle** : seuls les champs envoyés
   *  changent. `revisionAttendue` : la révision lue ; périmée → `ErreurVoix`
   *  409 (avec la révision courante), non enregistrée → 500. */
  savePreferences: async (
    changements: Partial<Omit<VoicePreferences, "revision">>,
    revisionAttendue?: number,
  ): Promise<{ preferences: VoicePreferences }> => {
    const res = await fetch(`${API_BASE}/voice/preferences`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...changements,
        ...(revisionAttendue !== undefined ? { revision_attendue: revisionAttendue } : {}),
      }),
    });
    if (!res.ok) {
      let detail: unknown = null;
      try { detail = (await res.json())?.detail; } catch { /* corps non JSON */ }
      const revision = typeof detail === "object" && detail !== null
        ? (detail as { revision?: number }).revision : undefined;
      const message = typeof detail === "string" ? detail
        : typeof detail === "object" && detail !== null
          ? (detail as { message?: string }).message ?? `${res.status}` : `${res.status}`;
      throw new ErreurVoix(res.status, message, revision);
    }
    return res.json();
  },
};

/** `GET /system/puissance` (`runtime/resources/puissance.py`) : chaque
 *  composant mesuré ou indisponible, et une somme **partielle** — jamais
 *  la consommation totale du PC, qu'aucun capteur ne mesure ici. */
export interface ComposantPuissanceDTO {
  composant: "gpu" | "cpu";
  statut: "mesure" | "indisponible" | "en_attente";
  watts?: number;
  source?: string;
  portee?: string;
  raison?: string;
}

export interface PuissanceDTO {
  composants: ComposantPuissanceDTO[];
  mesure_partielle_w: number | null;
  perimetre: string;
  total_pc_mesure: boolean;
  avertissement: string;
  horodatage: number;
}

export const systemClient = {
  puissance: () => fetchJSON<PuissanceDTO>("/system/puissance"),
  /** Le Cockpit interrogeait GET /health, qui est la sonde de vivacité
   *  héritée : elle renvoie `{"status": "ok", "uptime_seconds": …}` et rien
   *  d'autre. Le bandeau affichait donc « UNKNOWN » en permanence (le
   *  Cockpit compare à "HEALTHY") et n'avait aucun sous-système à lister.
   *  La vraie sonde agrégée est /system/health (34 services). Les deux sont
   *  interrogées : l'une pour le détail par sous-système, l'autre parce
   *  qu'elle seule expose l'uptime du processus. */
  health: async (): Promise<SystemHealth> => {
    const [agg, root] = await Promise.all([
      fetchJSON<SystemHealthWire>("/system/health"),
      fetchJSON<RootHealthWire>("/health").catch(() => ({} as RootHealthWire)),
    ]);
    // The wire payload's own `silent` array already distinguishes "no
    // telemetry accessor exists for this subsystem" from "reporting a real
    // problem" — both used to collapse into the same DEGRADED status here,
    // which made an architectural gap (12 of 35 subsystems, confirmed real)
    // read as 12 incidents. Read the real list rather than re-deriving it.
    const silent = new Set(agg.silent ?? []);
    const subsystems: SystemHealth["subsystems"] = {};
    for (const [name, info] of Object.entries(agg.detail ?? {})) {
      subsystems[name] = {
        status: silent.has(name) ? "NOT_INSTRUMENTED" : normaliseStatus(info?.status),
        message: info?.detail,
      };
    }
    return {
      status: normaliseStatus(agg.status),
      version: "",
      uptime_seconds: root.uptime_seconds ?? 0,
      subsystems,
    };
  },
  /** /system/statistics renvoie `{services: {<clé>: {…}}}`, pas les champs
   *  plats (`missions_total`, `agents_active`…) que le type SystemStatistics
   *  déclare. Toutes ces lectures valaient donc `undefined`, et la barre
   *  d'état affichait « 0/0 » partout en permanence. On projette ici la
   *  charge utile réelle sur le type attendu ; `raw` reste exposé pour les
   *  Centers qui ont besoin du détail par service. */
  statistics: async (): Promise<SystemStatistics> => {
    const raw = await fetchJSON<Record<string, any>>("/system/statistics");
    const svc = (raw?.services ?? {}) as Record<string, any>;
    const sched = svc.execution_engine?.scheduler ?? {};
    const coord = svc.execution_engine?.coordinator ?? {};
    const sup = svc.agent_supervisor ?? {};
    const mem = svc.memory_manager ?? {};
    const num = (v: unknown) => (typeof v === "number" ? v : 0);

    return {
      missions_total: num(sched.total),
      missions_active: num(sched.running) + num(sched.pending),
      missions_completed: num(sched.completed),
      missions_failed: num(sched.failed),
      agents_total: num(sup.total_agents) || num(coord.agents_registered),
      agents_active: num(sup.busy),
      runtimes_total: num(svc.runtime_orchestrator?.known_runtimes),
      runtimes_healthy: num(coord.runtimes_available),
      memory_entries:
        num(mem.episodic?.total) +
        num(mem.semantic?.total) +
        num(mem.procedural?.total_procedures),
      raw,
    } as SystemStatistics;
  },
  // GET /version n'existe pas (404) : méthode retirée (P-002 §7).
  /** HOS-075 — le rôle → modèle réel de config/models.yaml, croisé avec ce
   *  qu'Ollama tient réellement chargé. Alimente le sélecteur de modèle
   *  manuel de l'Assistant : chaque rôle proposé est un vrai modèle avec
   *  un vrai num_ctx, pas une liste inventée côté frontend. */
  models: () => fetchJSON<{
    models: SystemModelDTO[]; roles: SystemModelRoleDTO[];
    loaded_count: number; roles_sans_modele: string[];
  }>("/system/models"),
  /** Disques physiques ; une partition non montée a `occupation_mesuree:
   *  false` et aucun chiffre d'occupation — jamais un 0 % inventé. */
  disks: () => fetchJSON<{ disques: DisqueDTO[] }>("/system/disks").then((d) => d.disques),
  /** STT/TTS/vision/embedding/OCR/reranker/VAD/wakeword/classification —
   *  mesurés côté serveur (backend/capabilities/registry.py), jamais
   *  déclarés : un modèle sur le disque mais non câblé le dit. */
  specializedCapabilities: () =>
    fetchJSON<{ capabilities: Record<string, SpecializedCapabilityDTO> }>("/system/specialized-model-capabilities")
      .then((d) => Object.values(d.capabilities)),
  /** HOS-141 — le harnais sert-il vraiment, ou est-on retombé sur un agent
   *  jeté après chaque tâche ? Les deux modes produisent des résultats de
   *  **même forme** : sans cette route, la dégradation est invisible. */
  harnais: () => fetchJSON<HarnaisDTO>("/system/harnais"),
  /** Avant une mission : la machine peut-elle la porter ? Lecture seule. */
  diagnosticMission: (projet?: string) =>
    fetchJSON<{ niveau: "ok" | "attention" | "bloquant"; sondes: { nom: string; niveau: "ok" | "attention" | "bloquant" | "inconnu"; detail: string }[] }>(
      `/system/diagnostic-mission${projet ? `?projet=${encodeURIComponent(projet)}` : ""}`),
  /** Volet frontend (2026-09-26) : les options KV réellement supportées
   *  pour ce tag, et ce qui est appliqué là, maintenant — le backend
   *  reste la seule source, jamais une liste devinée côté client. */
  kvCapabilities: (tag: string) =>
    fetchJSON<KvCapabilitiesDTO>(`/system/model-runtime/kv-capabilities/${encodeURIComponent(tag)}`),
  /** Pose un override ctk/ctv et, si `tag` est le processus llama-server
   *  résident, déclenche le rechargement réel — jamais une simulation
   *  locale d'un état "appliqué". */
  setKvOverride: (tag: string, body: { ctk?: string; ctv?: string }) =>
    fetchJSON<KvOverrideResultDTO>(`/system/model-runtime/kv-override/${encodeURIComponent(tag)}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Fenêtre de contexte fixe, bornée côté serveur au contexte natif du
   *  GGUF (pas au plafond mesuré : changer le KV peut le dépasser). Elle
   *  l'emporte sur la fenêtre que demande chaque usage — assistant,
   *  missions, autonome. `clear: true` rend la fenêtre au catalogue. */
  setContextOverride: (tag: string, body: { num_ctx?: number; clear?: boolean }) =>
    fetchJSON<KvOverrideResultDTO>(`/system/model-runtime/context-override/${encodeURIComponent(tag)}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** L'échappatoire `extra_args` (MTP et tout flag futur) — jamais un
   *  interrupteur générique, voir le commentaire de la route. */
  setArgsOverride: (tag: string, body: { extra_args?: string[]; clear?: boolean }) =>
    fetchJSON<KvOverrideResultDTO>(`/system/model-runtime/args-override/${encodeURIComponent(tag)}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Alias d'affichage cosmétique, jamais un renommage du tag technique —
   *  aucun rechargement : rien de servi ne change. */
  setModelLabel: (tag: string, label: string | null) =>
    fetchJSON<{ tag: string; label: string | null }>(`/system/model-runtime/label/${encodeURIComponent(tag)}`, {
      method: "POST",
      body: JSON.stringify({ label }),
    }),
  /** Assignation modèle↔rôle (onglet Personnalisation, 2026-10-14) :
   *  l'effective, celle du catalogue, et les modèles compatibles. */
  roles: () => fetchJSON<{ roles: RoleAssignationDTO[]; historique?: RoleChangementDTO[] }>("/system/roles"),
  /** Le même modèle pour le chat, les missions et l'Atelier ; vide : un modèle par rôle. */
  modeleUnique: () => fetchJSON<ModeleUniqueDTO>("/system/modele-unique"),
  reglerModeleUnique: (modele: string) =>
    fetchJSON<ModeleUniqueDTO>("/system/modele-unique", { method: "POST", body: JSON.stringify({ modele }) }),
  /** Vaut tout de suite pour l'assistant, les missions et l'autonome ;
   *  422 si le modèle ne peut pas tenir ce rôle. */
  assignerRole: (role: string, model: string) =>
    fetchJSON<{ role: string; model: string }>(`/system/roles/${encodeURIComponent(role)}`, {
      method: "POST",
      body: JSON.stringify({ model }),
    }),
  retablirRole: (role: string) =>
    fetchJSON<{ role: string; efface: boolean }>(`/system/roles/${encodeURIComponent(role)}`, {
      method: "DELETE",
    }),
  /** Réflexion d'un modèle, durable et partout (2026-10-01) : true/false,
   *  null = politique par type de tâche. 422 sur un modèle sans interrupteur. */
  setReflexion: (tag: string, active: boolean | null) =>
    fetchJSON<{ tag: string; reflexion: boolean | null }>(
      `/system/models/${encodeURIComponent(tag)}/reflexion`, {
        method: "POST",
        body: JSON.stringify({ active }),
      }),
  /** Item 21 : réglages appris (seuils de Laya, ordre de routage). */
  reglagesAppris: () => fetchJSON<ReglagesAppris>("/system/reglages-appris"),
  diagnostiquerReglages: () =>
    fetchJSON<DiagnosticReglages>("/system/reglages-appris/diagnostic", { method: "POST" }),
  /** Premier appel : `approbation_requise`, rien ne change (Aegis). */
  appliquerReglage: (id: string) =>
    fetchJSON<{ statut: string; raison?: string; verification?: { conforme: boolean; raison: string } }>(
      `/system/reglages-appris/${encodeURIComponent(id)}/appliquer`, { method: "POST" }),
  retablirReglage: (id: string) =>
    fetchJSON<{ statut: string }>(
      `/system/reglages-appris/${encodeURIComponent(id)}/retablir`, { method: "POST" }),
};

/** §9.3 Lot D, item 21 : la boucle diagnostic → banc → approbation. */
export interface PropositionReglage {
  id: string;
  cible: string;
  actuelle: unknown;
  proposee: unknown;
  diagnostic: string;
  statut: "proposee" | "refusee_par_le_banc" | "a_mesurer" | "approbation_requise" | "appliquee" | "retablie";
  porte: { acceptee: boolean; raison: string };
  verification?: { conforme: boolean; raison: string };
  cree_le: number;
}

export interface ReglagesAppris {
  reglages: Record<string, { valeur: unknown; proposition: string }>;
  livres: Record<string, number>;
  propositions: PropositionReglage[];
}

export interface DiagnosticReglages {
  examen: Record<string, string>;
  propositions: PropositionReglage[];
}

export interface HarnaisDTO {
  actif: boolean;
  pret: boolean;
  explication: string;
  prerequis: { agent_installe: boolean; backend_joignable: boolean; mcp_declare: boolean };
  sessions_ouvertes: number;
}

export interface PartitionDTO {
  nom: string;
  etiquette: string | null;
  systeme_fichiers: string | null;
  chiffre: boolean;
  taille_octets: number;
  monte_sur: string | null;
  utilise_octets: number | null;
  occupation_mesuree: boolean;
}

export interface DisqueDTO {
  nom: string;
  modele: string | null;
  type: "nvme" | "ssd" | "hdd";
  taille_octets: number;
  partitions: PartitionDTO[];
  utilise_octets: number | null;
  taille_mesuree_octets: number;
  occupation_mesuree: boolean;
}

export interface SpecializedCapabilityDTO {
  category: string;
  provider: string;
  status: "real" | "declared_not_wired" | "compensated" | "on_disk_not_wired" | "not_available";
  detail: string;
  compensated_by: string | null;
}

/** One llama.cpp model whose GGUF is on this disk (GET /system/models,
 *  `models`, 2026-09-26) — what the Model Picker can really force. Window
 *  and VRAM are measured; KV is what is applied (override included);
 *  reasoning is what the model's own template accepts. */
export interface SystemModelDTO {
  tag: string;
  gguf: string;
  roles: string[];
  /** Mesuré : sait se servir des outils ; `null` = jamais essayé. */
  outils?: boolean | null;
  loaded: boolean;
  context_max: number;
  /** `context_length` natif du GGUF — la borne de l'éditeur de contexte ;
   *  `null` tant qu'il n'a pas été lu pour ce tag. */
  context_native: number | null;
  vram_gb: number | null;
  /** Un modèle à usage propre (documents, Jarvis) : les rôles qu'il peut tenir, souvent aucun. */
  reserve_a?: string[] | null;
  vision: boolean;
  kv_default: { ctk: string; ctv: string };
  kv_applied: { ctk: string; ctv: string };
  /** switch = on/off honoured; model = reasons on its own, only a budget
   *  bounds it; none = no reasoning channel. */
  thinking_control: "switch" | "model" | "none";
  reasoning_efforts: string[] | null;
  reasoning_budget_max: number | null;
  /** Réglage durable de l'opérateur : true/false, null = selon la tâche. */
  reflexion?: boolean | null;
  note: string | null;
  /** Jetons par seconde, mesurés une fois au réglage servi, datés (`config/models.yaml`). Absent : jamais mesuré. */
  vitesse?: { lecture?: number; code?: number; texte?: number; le: string } | null;
  /** Onglet Personnalisation (2026-10-09) : ce qui sert réellement une
   *  fois l'override appliqué, à côté de ce que l'opérateur a posé — pour
   *  préremplir un champ d'édition sans deviner depuis le résultat. */
  num_ctx_applied: number;
  num_ctx_override: number | null;
  extra_args_default: string[];
  extra_args_applied: string[];
  extra_args_override: string[] | null;
  /** Alias d'affichage cosmétique ; `null` = aucun, le tag s'affiche. */
  label: string | null;
}

/** Un changement de modèle, du plus récent au plus ancien. */
export interface RoleChangementDTO { role: string; avant: string | null; apres: string | null; le: number }

export interface RoleAssignationDTO {
  role: string;
  tier: string | null;
  description: string;
  /** Le modèle qui sert ce rôle maintenant, réassignation comprise. */
  model: string;
  /** Celui que `config/models.yaml` déclare. */
  model_defaut: string | null;
  override: boolean;
  num_ctx: number | null;
  reasoning_effort: string | null;
  /** `false` pour un rôle servi par son propre service (embedding,
   *  résumé de fond) — son modèle ne suivrait pas une réassignation. */
  reassignable: boolean;
  candidats: string[];
}

export interface RoleFactoryModeleDTO {
  role: string;
  description: string;
  /** Rôle de routage dont ce rôle hérite par défaut. */
  tier: string;
  type_tache: string;
  /** Le modèle qui sert ce rôle maintenant, override compris. */
  model: string | null;
  /** Celui que le routeur choisirait sans override. */
  model_defaut: string | null;
  override: boolean;
  /** Un override posé mais plus servable : ignoré, et dit. */
  override_ignore: boolean;
  /** Jamais passé par l'essai d'agent : un autre modèle peut le remplacer. */
  sans_essai?: boolean;
  candidats: string[];
  /** Sa place dans le parcours court ; `null` : l'étape y est sautée. */
  court?: "toujours" | "si besoin" | null;
}

export interface SystemModelRoleDTO {
  role: string;
  model: string;
  tier: string;
  vram_gb: number | null;
  always_loaded: boolean;
  /** Résident en VRAM. Sur cette machine un seul modèle l'est à la fois :
   *  `false` est donc le cas **normal**, pas une anomalie. */
  /** Un service à part, sur le processeur : rien à décharger de la carte. */
  processeur?: boolean;
  loaded: boolean;
  /** Présent sur le disque. `null` quand Ollama est injoignable — « on ne
   *  sait pas » n'est pas « absent » (HOS-139). */
  installe: boolean | null;
  description: string;
  /** `false` pour un modèle qu'Ollama a réellement installé mais qui n'a
   *  aucun rôle dans config/models.yaml — proposé quand même (l'opérateur
   *  sait ce qu'il fait), jamais mesuré pour l'agentique. `role` est alors
   *  `""` et `model` porte le tag Ollama littéral. */
  benchmarked: boolean;
  /** Niveaux d'effort de raisonnement réellement déclarés pour ce modèle
   *  (config/models.yaml, `llamacpp: <tag>.reasoning_efforts`) — `null`
   *  quand ce n'est pas déclaré, jamais une liste vide inventée
   *  (2026-09-26 llama.cpp chantier §12). */
  reasoning_efforts: string[] | null;
  /** Le budget par défaut que `config/models.yaml` déclare pour ce rôle —
   *  `null` distinct de `0` : `0` est un budget réel ("pas de réflexion"),
   *  `null` veut dire qu'aucun n'est configuré du tout (2026-09-26,
   *  volet frontend du chantier llama.cpp). */
  reasoning_budget_tokens: number | null;
  /** La borne réelle du contrôle numérique — le num_ctx du rôle, jamais un
   *  plafond inventé. `null` quand le rôle ne déclare pas de budget du
   *  tout : le contrôle doit alors rester désactivé/absent. */
  reasoning_budget_max: number | null;
}

/** Capacités KV cache réelles pour un tag llama.cpp catalogué — jamais une
 *  liste hardcodée côté frontend (GET /system/model-runtime/kv-capabilities/{tag}). */
export interface KvCapabilitiesDTO {
  tag: string;
  ctk_options: string[];
  ctv_options: string[];
  ctk_applied: string;
  ctv_applied: string;
  context_max: number;
  resident: boolean;
  resident_matches: boolean;
}

/** Résultat réel de POST /system/model-runtime/kv-override/{tag} — jamais
 *  "applied" sans avoir soit rechargé, soit expliqué que le rechargement
 *  est en attente du prochain chargement de ce tag. */
export interface KvOverrideResultDTO {
  tag: string;
  ctk_applied: string;
  ctv_applied: string;
  context_applied?: number;
  extra_args_applied?: string[];
  reload_triggered: boolean;
  reloaded: boolean;
  status: "applique" | "deja_applique" | "en_attente";
  /** Présent seulement quand `status === "en_attente"` pour un tag
   *  résident : qui tient le bail qui a refusé le rechargement immédiat. */
  raison?: string;
}
