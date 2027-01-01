import { fetchJSON } from "./base";

// ── Security & System (RC3: these Centers had no data source at all) ──
//
// security-center.tsx imported only useState and rendered MOCK_STATUS /
// MOCK_TRUST_SCORES — 42 permissions, trust scores of 94.2/88.5/82.1 — all
// invented in the browser while /api/v1/security/status returned real values.
// system-center.tsx was the same.

export interface SecurityStatusDTO {
  permissions: { total_permissions: number; total_policies: number; history_entries?: number };
  trust: {
    total_agents: number;
    average_score: number;
    by_level: Record<string, number>;
    total_violations?: number;
    total_approvals?: number;
  };
  threats?: Record<string, unknown>;
  isolation?: Record<string, unknown>;
}

/** Le curseur d'autonomie (§17.5) et ce que chaque cran change réellement.
 *
 * `always_validated` liste les catégories qu'aucun niveau ne débloque
 * (§17.3). Elle vient du backend et non d'une constante ici : la
 * conséquence d'un réglage de sécurité appartient au module qui l'applique,
 * pas à celui qui le dessine — sans quoi l'interface finirait par promettre
 * une permissivité que le moteur refuse. */
/** Une categorie de la matrice Aegis — la politique REELLEMENT appliquee
 *  (G-37). `AegisEngine` relit cette matrice a chaque evaluation.
 *
 *  A ne pas confondre avec `PolicyRule`, qui decrit les dix regles de
 *  `backend/policy/` : elles ne sont evaluees nulle part
 *  (`set_policy_engine` n'est jamais appele) et, sur deux d'entre elles,
 *  elles CONTREDISENT celle-ci. */
export interface CategorieAegis {
  nom: string;
  mutating: boolean;
  path_based: boolean;
  mandatory_validation: boolean;
  min_autonomy_for_auto_allow: string | null;
  /** Ce que la categorie donne AU NIVEAU COURANT : `humain` | `autorise`.
   *  Deduit par le backend depuis la meme comparaison qu'Aegis fait —
   *  jamais recalcule a l'ecran, ou les deux divergeraient. */
  effet_courant: string;
}

export interface AutonomyDTO {
  level: string;
  levels: { name: string; effect: string }[];
  overridden: boolean;
  /** Secondes Unix ; `null` quand le niveau n'a pas de fin. */
  expire_a?: number | null;
  always_validated: string[];
  categories?: CategorieAegis[];
}

/** Une entree de `SecurityEngine.permissions` (HOS-057), servie par
 *  `/security/policies`. La forme suit `PermissionPolicy.to_dict()` ; tous
 *  les champs sont optionnels parce que la liste est vide sur cette
 *  installation et qu'aucune mesure n'a pu en fixer la forme exacte. */
export interface PolitiqueSecurite {
  id?: string;
  name?: string;
  resource_type?: string;
  action?: string;
  effect?: string;
  [k: string]: unknown;
}

/** Hermes Mobile (§9.3b) — `backend/mobile/routes.py`. Le Cockpit crée
 *  les codes d'appariement et révoque les appareils ; le téléphone, lui,
 *  ne détient jamais le jeton d'API. */
export interface AppareilMobileDTO {
  id: string;
  nom: string;
  portees: string[];
  cree_a: number;
  vu_a: number | null;
  /** Sa dernière séance « Essayer ce téléphone » (Options). */
  essais?: { le: number; resultats: Record<string, { ok: boolean; detail: string }> } | null;
  revoque_a: number | null;
  actif: boolean;
  /** Jamais révoqué, mais plus vu depuis trop longtemps : ses jetons sont morts, il doit être relié à nouveau. */
  expire?: boolean;
  /** Secondes Unix : au-delà, sans visite d'ici là, l'appareil expire. */
  expire_a?: number | null;
}
export interface AppariementDTO {
  code: string;
  scopes: string[];
  expires_at: number;
  pair_url: string;
  remote_url: string;
  qr_svg: string;
  /** Vides quand la liaison sans compte est coupée. */
  liaison_url?: string;
  liaison_qr_svg?: string;
  envoi?: EnvoiDTO;
}
/** La page qui donne l'application au téléphone, un quart d'heure (`backend/mobile/envoi.py`). */
export interface EnvoiDTO {
  disponible: boolean;
  ouvert: boolean;
  pages: number;
  envois: number;
  recus: number;
  pare_feu: string;
}
/** La liaison sans compte (`backend/mobile/liaison.py`). */
export interface LiaisonDTO {
  active: boolean;
  etat: "arret" | "demarre" | "pret" | "hors_ligne" | "erreur";
  erreur: string;
  identifiant: string;
  relies: number;
}
export const mobileClient = {
  liaison: () => fetchJSON<LiaisonDTO>("/mobile/liaison"),
  reglerLiaison: (active: boolean) => fetchJSON<LiaisonDTO>("/mobile/liaison", { method: "POST", body: JSON.stringify({ active }) }),
  devices: () =>
    fetchJSON<{ devices: AppareilMobileDTO[]; remote_url: string; scopes: string[] }>("/mobile/devices"),
  envoi: () => fetchJSON<EnvoiDTO>("/mobile/envoi"),
  pairing: (scopes?: string[], envoyer = false) =>
    fetchJSON<AppariementDTO>("/mobile/pairing", {
      method: "POST",
      body: JSON.stringify({ ...(scopes ? { scopes } : {}), ...(envoyer ? { envoyer } : {}) }),
    }),
  /** Accorder ou retirer une portée à un appareil apparié (`complet` = le Cockpit entier, jamais d'office). */
  setScope: (deviceId: string, scope: string, granted: boolean) =>
    fetchJSON<{ device: AppareilMobileDTO }>(`/mobile/devices/${deviceId}/scopes`, {
      method: "POST",
      body: JSON.stringify({ scope, granted }),
    }),
  revoke: (deviceId: string) =>
    fetchJSON<{ revoked: boolean }>("/mobile/revoke", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId }),
    }),
};

/** Un dossier de l'ordinateur que l'assistant peut lire, jamais modifier (`backend/security/dossiers_lecture.py`). */
export interface DossierLectureDTO { chemin: string; nom: string; present: boolean; ecriture?: boolean }

/** `backend/security/regles_permanentes.py` : `projet` vide = partout ; un `modele` fini par « … » couvre un début de commande. */
export interface ReglePermanenteDTO { id: string; modele: string; projet: string; creee_le: number; derniere_utilisation: number | null; utilisations: number }
export interface SuggestionDTO { modele: string; projet: string; commande: string; fois: number }
/** `backend/security/ecritures_hors_projet.py` : l'état d'un fichier juste avant que l'assistant le change. */
export interface CopieDTO { id: string; chemin: string; le: number; existait: boolean; annulee: boolean }
export type ModeAccord = "demander" | "modifier" | "autonome";

export const securityClient = {
  dossiersLecture: () => fetchJSON<{ dossiers: DossierLectureDTO[] }>("/security/dossiers-lecture"),
  ouvrirDossier: (chemin: string, ecriture = false) => fetchJSON<{ dossiers: DossierLectureDTO[] }>("/security/dossiers-lecture",
    { method: "POST", body: JSON.stringify({ chemin, ecriture }) }),
  autorisations: () => fetchJSON<{ regles: ReglePermanenteDTO[]; dossiers: DossierLectureDTO[]; suggestions: SuggestionDTO[]; modifications: CopieDTO[] }>("/security/autorisations"),
  ajouterRegle: (commande: string, projet: string, partout = false) => fetchJSON<ReglePermanenteDTO>("/security/regles",
    { method: "POST", body: JSON.stringify({ commande, projet, partout }) }),
  retirerRegle: (id: string) => fetchJSON<{ regles: ReglePermanenteDTO[] }>(`/security/regles/${id}`, { method: "DELETE" }),
  modifications: (conversationId: string) => fetchJSON<{ modifications: CopieDTO[] }>(
    `/security/modifications?conversation_id=${encodeURIComponent(conversationId)}`),
  annulerModification: (id: string) => fetchJSON<CopieDTO>(`/security/modifications/${id}/annuler`, { method: "POST" }),
  modeAccord: (conversationId: string) => fetchJSON<{ mode: ModeAccord }>(`/security/modes/${encodeURIComponent(conversationId)}`),
  choisirModeAccord: (conversationId: string, mode: ModeAccord) => fetchJSON<{ mode: ModeAccord }>(
    `/security/modes/${encodeURIComponent(conversationId)}`, { method: "PUT", body: JSON.stringify({ mode }) }),
  fermerDossier: (chemin: string) => fetchJSON<{ dossiers: DossierLectureDTO[] }>(
    `/security/dossiers-lecture?chemin=${encodeURIComponent(chemin)}`, { method: "DELETE" }),
  status: () => fetchJSON<SecurityStatusDTO>("/security/status"),
  autonomy: () => fetchJSON<AutonomyDTO>("/security/autonomy"),
  setAutonomy: (level: string) =>
    fetchJSON<AutonomyDTO>("/security/autonomy", {
      method: "PUT",
      body: JSON.stringify({ level }),
    }),
  resetAutonomy: () =>
    fetchJSON<AutonomyDTO>("/security/autonomy", { method: "DELETE" }),
  // G-39 : servi par `SecurityEngine.permissions` (HOS-057). Il rend `[]`
  // sur cette installation — rien ne l'alimente. L'ecran l'affiche comme
  // tel : c'est ce qu'on sait, et c'est mieux que les six lignes inventees
  // qu'il montrait a la place.
  policies: () => fetchJSON<PolitiqueSecurite[]>("/security/policies"),
  threats: (limit = 50) => fetchJSON<Record<string, unknown>[]>(`/security/threats?limit=${limit}`),
  // Seule route qui rend un score par agent (`SecurityEngine.trust`) — la
  // liste `/security/status` ne rend que des agrégats. Un appel par agent
  // connu (`useAgents`), pas une liste : la route ne l'offre pas. `score`
  // démarre à 50.0/UNKNOWN pour tout agent jamais noté — pas un 0 fabriqué.
  trust: (agentId: string) =>
    fetchJSON<{
      agent_id: string; score: number; level: string; total_tasks: number;
      success_rate: number; policy_violations: number; human_approvals: number;
      recent_behavior: number; updated_at: string;
    }>(`/security/trust/${encodeURIComponent(agentId)}`),
};

export interface SubsystemHealthDTO {
  status: string;
  services: number;
  by_status: Record<string, number>;
  unhealthy: string[];
  silent: string[];
  detail: Record<string, { status: string; detail?: string }>;
}

export const subsystemClient = {
  health: () => fetchJSON<SubsystemHealthDTO>("/system/health"),
  ready: () => fetchJSON<Record<string, unknown>>("/system/ready"),
  statistics: () => fetchJSON<Record<string, unknown>>("/system/statistics"),
  dependencies: () => fetchJSON<Record<string, unknown>>("/system/dependencies"),
};
