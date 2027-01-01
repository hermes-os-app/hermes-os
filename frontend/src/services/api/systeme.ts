import { API_BASE } from "./base";

// ── System ──────────────────────────────────────────
/** Voix (HOS-173).
 *
 *  Le serveur ne transcrit ni ne synthétise : le navigateur le fait sans
 *  rien coûter au GPU, et sur 16 Gio partagés avec le modèle des missions
 *  cela décide. Ce client ne porte donc que les réglages et le rapport de
 *  capacités — lequel interroge les fournisseurs plutôt que de les
 *  déclarer. */
export type ModeVocal = "silencieux" | "reponses" | "mains_libres";

export interface VoicePreferences {
  /** Langue de la **dictée** (BCP-47) — ce que le micro entend. */
  langue_dictee: string;
  /** Langue de la **synthèse** — ce que la voix lit. Indépendante de la
   *  précédente : on dicte en français et l'on se fait lire de l'anglais. */
  langue_synthese: string;
  voix: string;
  debit: number;
  hauteur: number;
  /** Le mode vocal de l'Assistant : une seule valeur, là où trois booléens
   *  (silencieux, lecture automatique, mains libres) pouvaient se
   *  contredire. */
  mode_vocal: ModeVocal;
  /** En mode « réponses », lire aussi les réponses aux messages **écrits**.
   *  Faux : l'Assistant ne lit que la réponse à ce qui a été dit. */
  lire_tours_ecrits: boolean;
  /** `serveur` = les modèles locaux (Pocket TTS, faster-whisper) ; `navigateur`
   *  = les API Web Speech. Le serveur est le défaut : c'est la meilleure
   *  qualité, elle est installée, et elle ne coûte rien à la VRAM — les
   *  deux modèles tournent sur CPU. */
  moteur: "serveur" | "navigateur";
  /** La voix du serveur, au format `pocket/estelle` ou
   *  `pocket/estelle` — distincte de `voix`, qui nomme une voix
   *  du navigateur (Voice 2.0). */
  voix_serveur: string;
  /** En mains libres, attendre « hey Mycroft » avant d'écouter. */
  mot_eveil: boolean;
  /** Numéro d'écriture du serveur. Renvoyé en `revision_attendue` : une
   *  modification faite sur une version dépassée est refusée (409). */
  revision: number;
}

/** Ce qu'un moteur de synthèse applique réellement (`/voice/state`). */
export interface CapacitesMoteur {
  debit: boolean;
  hauteur: boolean;
  style: boolean;
  streaming: boolean;
  annulation: boolean;
  voix_predefinies: boolean;
  conception: boolean;
  clonage: boolean;
  langues: string[];
}

export interface EtatMoteur {
  id: string;
  nom: string;
  genre: string;
  ou: string;
  statut:
    | "disponible" | "indisponible" | "dependance_manquante" | "installation"
    | "initialisation" | "erreur" | "non_verifie";
  detail: string;
  capacites: CapacitesMoteur;
  /** Une phrase par fonction absente — affichée à côté du contrôle désactivé. */
  limites: Record<string, string>;
}

export interface VoiceState {
  preferences: VoicePreferences;
  capacites: VoiceCapability[];
  ecoute?: VoiceCapability[];
  voix_serveur?: VoixServeur[];
  moteurs?: EtatMoteur[];
  /** Moteurs qui créent des voix (Qwen3-TTS) — jamais ceux du chat vocal. */
  moteurs_creation?: EtatMoteur[];
}

/** Le catalogue de voix de Kyutai : `id` est celui que portent les réglages (`pocket/<nom>`). */
export interface VoixCatalogue { id: string; nom: string; libelle: string; langue: string; origine: string; licence: string; octets: number; ajoutee: boolean; retirable: boolean }
export interface CatalogueVoixDTO { pret: boolean; voix: VoixCatalogue[]; langues: { code: string; installee: boolean; octets: number }[] }

export interface ProfilVocalDTO {
  id: string;
  nom: string;
  origine: "predefinie" | "description" | "echantillon";
  description: string;
  par_defaut: boolean;
  consentement: { atteste: boolean; horodatage: string; attestant: string } | null;
  reference: { duree_s: number; transcription: string; origine_moteur: string } | null;
  rendus: Record<string, { statut: "a_preparer" | "pret" | "erreur"; detail: string }>;
  cree_le: string;
}

export interface TacheVoixDTO {
  id: string;
  genre: string;
  statut: "en_cours" | "termine" | "erreur" | "interrompu";
  erreur: string | null;
  resultat: Record<string, unknown> | null;
}

export interface InstallationMoteurDTO {
  moteur: string;
  nom: string;
  installable: boolean;
  epingle: boolean;
  statut: "non_installe" | "en_cours" | "installe" | "erreur" | "interrompu" | "annule";
  erreur?: string | null;
  journal: string[];
  environnement: string;
}

export interface RegleProDTO {
  id?: string; langue: "*" | "fr" | "en"; motif: string; remplacement: string;
  mot_entier: boolean; sensible_casse: boolean;
}
export interface ReglageMoteurDTO {
  cle: string; libelle: string; min: number; max: number; pas: number; defaut: number; aide: string; entier: boolean;
}
export interface ReglagesMoteursDTO {
  schema: Record<string, ReglageMoteurDTO[]>; valeurs: Record<string, Record<string, number>>;
}
export interface ReglagesContexteDTO { voix_serveur: string | null; debit: number | null; profil_id: string | null }
export interface MesureLaboDTO {
  voix: string; debit: number; duree_audio_s: number; generation_s: number; rtf: number | null;
  charge_inclus: boolean; audio_base64: string;
}
export interface DiagnosticMoteurDTO {
  moteur: string; nom: string;
  etapes: Record<string, { resultat: boolean | string; detail: string } | number | "non mesuré">;
}

export async function appelVoix<T>(chemin: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${chemin}`, init);
  if (!res.ok) {
    let detail = "";
    try { const j = await res.json(); detail = typeof j?.detail === "string" ? j.detail : JSON.stringify(j?.detail ?? ""); } catch { /* corps non JSON */ }
    throw new ErreurVoix(res.status, detail || `${res.status}`);
  }
  return res.json();
}
export const jsonVoix = (methode: string, corps?: unknown): RequestInit => ({
  method: methode, headers: { "Content-Type": "application/json" },
  ...(corps !== undefined ? { body: JSON.stringify(corps) } : {}),
});

/** Ce que le serveur a réellement fait d'une demande de synthèse. */
export interface SynthesePortee {
  audio: Blob;
  /** La voix qui a parlé (`pocket/estelle`). */
  voix: string;
  /** La langue réellement prononcée. */
  langue: string;
  /** Pourquoi une autre voix que celle demandée a parlé, sinon vide. */
  repli: string;
  /** Pourquoi la langue demandée n'a pas été prononcée, sinon vide. */
  langueRepli: string;
}

/** Une erreur du serveur avec son statut — le client distingue « périmée »
 *  (409) de « non enregistrée » (500) sans relire un message. */
export class ErreurVoix extends Error {
  constructor(public statut: number, message: string, public revision?: number) {
    super(message);
    this.name = "ErreurVoix";
  }
}

/** Une voix que le serveur peut réellement prendre (`/voice/state`). */
export interface VoixServeur {
  id: string;
  famille: "pocket" | "profil";
  nom: string;
  debit_reglable: boolean;
}

export interface VoiceCapability {
  nom: string;
  genre: string;
  ou: string;
  disponible: boolean;
  detail: string;
}
