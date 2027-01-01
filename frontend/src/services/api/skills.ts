import type { Skill, SkillSelection } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";

// ── Skills ───────────────────────────────────────────
/** Les competences que Hermes Agent porte reellement (HOS-176).
 *
 *  Distinct de `skillsClient.list()`, qui sert le registre du
 *  `SkillDistributor` — vide, mesure a `count: 0`. Les fondre ferait croire
 *  le distributeur peuple. */
// La provenance d'une competence : une categorie BORNEE et la preuve qui la
// soutient. La preuve n'est pas decorative — une categorie seule serait une
// affirmation d'interface, et c'est precisement ce que G-27 interdit.
//
// `sans_marqueur` n'est PAS « utilisateur » : `created_by: null` couvre a la
// fois « creee au premier plan » et « aucune origine enregistree », et rien
// ne les separe. `conflit` = deux enregistrements pour un meme dossier ;
// l'ecran montre les deux valeurs plutot que d'en choisir une.
export type SkillProvenance =
  | "systeme_intacte" | "systeme_modifiee" | "posee_par_le_hub"
  | "generee_par_l_agent" | "sans_marqueur" | "conflit" | "inconnue";

// Le niveau de confiance d'une competence (§9.3 Lot C, item 14). Borne
// cote backend (`skills/security.py`) : `signature_invalide` et
// `empreinte_divergente` disent que le disque a change sous une reference,
// et ces competences sont retirees du rappel des briefs. La preuve et le
// motif accompagnent toujours le niveau.
export type SkillConfiance =
  | "signee_operateur" | "signature_invalide" | "empreinte_divergente"
  // §9.3 Lot D item 24 : posee par import, conforme a son examen de
  // quarantaine, non signee.
  | "importee_non_signee"
  | "empreinte_connue" | "inconnue";

export interface ResultatSignature {
  statut: "signees" | "approbation_requise" | "refusee" | "indisponible";
  raison?: string;
  skills?: Record<string, { confiance: SkillConfiance; confiance_preuve: string }>;
}

export interface AgentSkills {
  total: number;
  racine: string;
  confiance?: {
    comptes: Record<SkillConfiance, number>;
    // Empreinte de la cle publique de l'operateur — jamais la cle.
    cle_operateur: string | null;
    cle_etat: string;
    signatures_orphelines: string[];
  };
  domaines: {
    nom: string;
    competences: {
      nom: string;
      description: string;
      provenance: SkillProvenance;
      provenance_preuve: string;
      provenance_conflit?: string[];
      confiance?: SkillConfiance;
      confiance_preuve?: string;
      confiance_motif?: string;
      signee_le?: string;
      signee_par?: string;
    }[];
  }[];
  // Pourquoi aucune competence n'est rattachee a un Run : mesure G-27.
  correlation_impossible: string;
}

/** Ce que `GET /skills/observations` rend : quel Run a mute quelle Skill
 *  (G-34, HOS-282).
 *
 *  A ne pas confondre avec `AgentSkills`, qui est l'**inventaire** des
 *  soixante-cinq competences installees. Ici ce sont les **mutations**
 *  observees par le plugin depuis qu'il tourne : une competence de
 *  l'inventaire n'apparait ici que si elle a ete creee ou modifiee pendant
 *  un tour observe. Les deux populations ne se recouvrent pas, et l'ecran
 *  ne doit jamais deduire l'une de l'autre. */
export interface MutationObservee {
  skill: string;
  action: string;
  provenance: string;
  turn_id: string;
  observe_a: number;
}

/** Pourquoi une mutation n'est rattachee a aucun Run. Borne cote backend :
 *  `sans_etiquette` = le tour ne portait pas de `turnId` (hors Run, ou agent
 *  non patche) ; `etiquette_non_resolue` = une etiquette existe mais Hermes
 *  OS n'a pas la relation — jamais frappee ici, ou elaguee par les sept
 *  jours de retention du bus. Les deux se lisent « aucun Run », jamais
 *  « pas de Run ». */
export type RaisonSansRun = "sans_etiquette" | "etiquette_non_resolue";

export interface RunObserve {
  run: string;
  /** `null` = ce Run n'est pas dans le Run Ledger. A ne lire ainsi que si
   *  `registre_lisible` : sinon c'est la panne qui parle, pas le registre. */
  detail: {
    mission: string;
    objectif: string;
    statut: string;
    agent: string;
  } | null;
  skills: MutationObservee[];
}

export interface ObservationsSkills {
  retention_jours: number;
  /** Un `state.json` du plugin a ete trouve. `false` couvre trois causes
   *  indistinguables d'ici — plugin absent, desactive, ou qui n'a rien vu. */
  etat_lisible: boolean;
  observees: number;
  registre_lisible: boolean;
  runs: RunObserve[];
  non_rattachees: (MutationObservee & { raison: RaisonSansRun })[];
}

/** Ce que `GET /skills/gouvernance` rend : le dossier du cycle de vie des
 *  Skills, tenu par l'agent et VERIFIE par Hermes OS (G-35, HOS-283).
 *
 *  Trois populations a ne pas confondre, et l'ecran ne doit jamais deduire
 *  l'une de l'autre : `AgentSkills` est l'INVENTAIRE installe ;
 *  `ObservationsSkills` sont les MUTATIONS observees pendant un Run ; ici
 *  ce sont les OPERATIONS de cycle de vie ecrites par le hub de l'agent —
 *  une competence creee par l'agent lui-meme n'y figure pas. */
export interface OperationSkill {
  horodatage: string;
  /** `INSTALL` | `BLOCKED` | `UNINSTALL`, ou `""` quand la ligne du
   *  journal n'a pas la forme attendue : elle est alors rendue entiere
   *  dans `detail` plutot que devinee. */
  action: string;
  skill: string;
  source: string;
  confiance: string;
  verdict: string;
  detail: string;
}

/** L'etat d'une competence posee, confronte au disque. Borne cote backend.
 *  `conforme` = l'empreinte recalculee egale celle enregistree ;
 *  `alteree` = le dossier a change depuis le scan ;
 *  `annoncee_absente` = le verrou l'annonce, le dossier n'est pas la. */
export type EtatPosee = "conforme" | "alteree" | "annoncee_absente";

export interface SkillPosee {
  nom: string;
  source: string;
  identifiant: string;
  confiance: string;
  verdict: string;
  chemin: string;
  empreinte_attendue: string;
  /** `""` quand le dossier n'est pas la — jamais un zero ni un « ok ». */
  empreinte_reelle: string;
  etat: EtatPosee;
  /** Findings du scanner comptes par severite. Comptes et non recopies :
   *  le detail porte le chemin et l'extrait du fichier incrimine. */
  findings: Record<string, number>;
}

/** Le resultat d'une demande de pose, tel que le DISQUE le dit (G-36).
 *
 *  `skills.manage install` rend `{"installed": true}` dans tous les cas,
 *  y compris apres un blocage du scanner : rien de ce qui suit ne vient de
 *  cette reponse. `posee` exige une clef neuve dans le verrou dont le
 *  dossier verifie son empreinte ; `sans_effet` couvre ce que l'agent ne
 *  garde pas — nom introuvable, deja posee sans `--force`. */
export type StatutInstallation =
  | "posee"
  | "bloquee_par_le_scanner"
  | "sans_effet"
  | "approbation_requise"
  | "refusee"
  | "indisponible";

export interface ResultatInstallation {
  statut: StatutInstallation;
  raison?: string;
  skill?: string;
  verifiee?: SkillPosee;
  journal?: string[];
  action_type?: string;
}

export interface GouvernanceSkills {
  /** Distingue « l'agent n'a jamais rien pose par le hub » de « Hermes OS
   *  n'a pas su lire son dossier ». Un ecran vide dirait sinon la meme
   *  chose dans les deux cas, et le second est une panne. */
  dossier_lisible: boolean;
  racine: string;
  operations: OperationSkill[];
  posees: SkillPosee[];
  alertes: { alterees: number; absentes: number; bloquees: number };
  /** Ce que ce dossier ne peut PAS montrer, dit plutot que taire. */
  angle_mort: string;
}

/** L'etat d'un fichier entre `before` et `after` d'une entree de ledger.
 *  Borne cote backend, derive directement des sha256 de l'entree — jamais
 *  fabrique. */
export type EtatFichierVersion = "ajoute" | "supprime" | "modifie" | "inchange";

export interface FichierVersion {
  chemin: string;
  etat: EtatFichierVersion;
}

/** Ce que `GET /skills/versions` rend : le ledger de mutations de l'agent,
 *  LU (G-42, HOS-303).
 *
 *  §10 attendait le versioning et le rollback. Le ledger qui les
 *  porterait existe cote agent (`tools/skill_ledger.py`) ; cette entree EST
 *  la version — jamais un horodatage ou un hash de fichier fabrique. A ne
 *  pas confondre avec `GouvernanceSkills` (les poses du hub) ni
 *  `ObservationsSkills` (les mutations rattachees a un Run) : ici, c'est
 *  CHAQUE mutation que l'agent a ecrite dans son ledger propre. */
export interface EntreeVersion {
  id: string;
  horodatage: string;
  /** `"acteur_inconnu"` couvre une entree qui ne porte aucun des trois
   *  acteurs que l'agent ecrit (`curator` | `agent` | `user`) — jamais
   *  devine. */
  acteur: "curator" | "agent" | "user" | "acteur_inconnu";
  action: string;
  skill: string;
  fichiers: FichierVersion[];
  rollback_de: string | null;
  absorbe_dans: string | null;
}

export interface VersionsSkills {
  /** Distingue « aucune mutation n'a jamais ete ecrite » de « Hermes OS
   *  n'a pas su lire le fichier ». */
  ledger_lisible: boolean;
  racine: string;
  total: number;
  entrees: EntreeVersion[];
  /** Toujours `false` aujourd'hui : le declenchement du rollback existe
   *  cote agent mais n'a pas de RPC, meme DEFER que la pose avant G-36. */
  rollback_declenchable: boolean;
  rollback_absent_raison: string;
}

/** Ce que `GET /skills/candidates` rend (§9.3 Lot D, item 22) : les suites
 *  d'outils que l'agent a réellement rejouées, avec la base consignée —
 *  « aucune candidate » ne se lit pas pareil sur trois tours et sur trois mille. */
export interface CandidateSkill {
  cle: string;
  sequence: string[];
  tours: number;
  occurrences: number;
  sources: string[];
  workspaces: number;
  premiere: string;
  derniere: string;
  preuves: string[];
}
export interface CandidatesSkills {
  base: { tours_consignes: number; tours_aboutis: number; appels: number;
          sources: number; depuis: string | null };
  seuils: { longueur_min: number; longueur_max: number; tours_min: number;
            sources_min: number };
  candidates: CandidateSkill[];
  retenues: string[];
}
export interface BrouillonSkill {
  id: string; le: number; genre: "travail" | "conversation"; source: string; titre: string; modele: string; texte: string; defauts: string[]; installe: string | null;
}
export interface BrouillonsSkills { brouillons: BrouillonSkill[]; resultat: (Partial<BrouillonSkill> & { statut?: string; raison?: string; skill?: string }) | null }
export interface PropositionCandidate {
  statut: "approbation_requise" | "retenue" | "refusee" | "indisponible";
  raison?: string;
  brouillon?: string;
}

/** L'examen d'une Skill tierce en quarantaine (item 24). */
/** Banc d'impact d'une Skill (§9.3 Lot D, item 23) : la même épreuve
 *  avec et sans elle, verdict lu sur le disque. */
export interface EpreuveBanc {
  competence: string;
  consigne: string;
  verification: string;
  fichiers?: Record<string, string>;
  fichiers_verification?: Record<string, string>;
  essais?: number;
  modele?: string;
}

export interface BilanBanc {
  verdict: "aide" | "nuit" | "sans_effet_mesurable" | "non_concluant" | "invalide" | "incomplet";
  lecture: string;
  avec: { reussis: number; comptes: number };
  sans: { reussis: number; comptes: number };
  p: number;
  p_minimal: number;
  essais_en_erreur: number[];
  delais_depasses: number[];
  avec_sans_ouverture: number[];
}

export interface ResumeBanc {
  id: string;
  statut: "en_cours" | "termine" | "erreur" | "interrompu";
  competence: string;
  modele: string;
  debut: number;
  fin: number | null;
  bilan: BilanBanc | null;
  essais_faits: number;
  essais_prevus: number;
}

export interface EssaiBanc {
  n: number;
  bras: "avec" | "sans";
  statut: "reussi" | "echoue" | "erreur";
  duree_s?: number;
  delai_depasse?: boolean;
  erreur?: string;
  trace?: { indexee: boolean | null; ouverte: boolean; tentee?: boolean; appels_outils: number | null; jetons_sortie: number | null };
  verification?: { reussi: boolean | null; code: number | null; sortie: string };
}

export interface Banc extends Omit<ResumeBanc, "essais_faits" | "essais_prevus"> {
  epreuve: EpreuveBanc & { essais: number };
  essais: EssaiBanc[];
  erreur?: string;
}

export interface ExamenImport {
  statut: "examinee" | "refuse";
  motif?: string;
  raison?: string;
  id?: string;
  nom?: string;
  nom_agent?: string;
  description?: string;
  fichiers?: Record<string, string>;
  scripts_exclus?: string[];
  empreinte?: string;
  outils?: { outils: string[]; traduits: Record<string, string>; inconnus: string[] };
  installable?: boolean;
  raisons?: string[];
}
export type SourceImport =
  | { type: "github"; depot: string; chemin?: string; ref?: string }
  | { type: "agentskills"; url: string };

export const skillsClient = {
  list: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params) : "";
    // {skills, count, stats} envelope — the last of the query-string list
    // methods that a literal-path contract check could not reach (R-004).
    return fetchJSON<unknown>(`/skills${qs}`).then((d) => unwrap<Skill>(d, "skills"));
  },
  get: (id: string) => fetchJSON<Skill>(`/skills/${id}`),
  agentSkills: () => fetchJSON<AgentSkills>("/skills/agent"),
  observations: () =>
    fetchJSON<ObservationsSkills>("/skills/observations"),
  gouvernance: () => fetchJSON<GouvernanceSkills>("/skills/gouvernance"),
  versions: (params?: { skill?: string; limite?: number }) => {
    const p = new URLSearchParams();
    if (params?.skill) p.set("skill", params.skill);
    if (params?.limite) p.set("limite", String(params.limite));
    const qs = p.toString() ? `?${p}` : "";
    return fetchJSON<VersionsSkills>(`/skills/versions${qs}`);
  },
  installer: (identifiant: string) =>
    fetchJSON<ResultatInstallation>("/skills/installer", {
      method: "POST",
      body: JSON.stringify({ identifiant }),
    }),
  candidates: () => fetchJSON<CandidatesSkills>("/skills/candidates"),
  // Premier appel : `approbation_requise`, rien n'est ecrit. La sequence est
  // recalculee cote serveur depuis la seule cle.
  proposerCandidate: (cle: string) =>
    fetchJSON<PropositionCandidate>("/skills/candidates/proposer", {
      method: "POST",
      body: JSON.stringify({ cle }),
    }),
  examinerImport: (source: SourceImport, inclureScripts = false) =>
    fetchJSON<ExamenImport>("/skills/importer", {
      method: "POST",
      body: JSON.stringify({ source, inclure_scripts: inclureScripts }),
    }),
  lireImport: (id: string) =>
    fetchJSON<ExamenImport>(`/skills/importer/${encodeURIComponent(id)}`),
  installerImport: (id: string) =>
    fetchJSON<ResultatInstallation>(
      `/skills/importer/${encodeURIComponent(id)}/installer`,
      { method: "POST" },
    ),
  // Audit F6 : une réussite devient une compétence. Rédigée par un modèle, relue ici, posée avec l'accord d'Aegis.
  brouillons: () => fetchJSON<BrouillonsSkills>("/skills/brouillons"),
  rediger: (c: { genre: "travail" | "conversation"; source: string }) => fetchJSON<BrouillonsSkills>("/skills/brouillons", { method: "POST", body: JSON.stringify(c) }),
  corriger: (c: { id: string; texte: string }) => fetchJSON<BrouillonsSkills>(`/skills/brouillons/${c.id}`, { method: "PUT", body: JSON.stringify({ texte: c.texte }) }),
  installerBrouillon: (id: string) => fetchJSON<BrouillonsSkills>(`/skills/brouillons/${id}/installer`, { method: "POST" }),
  retirerBrouillon: (id: string) => fetchJSON<BrouillonsSkills>(`/skills/brouillons/${id}`, { method: "DELETE" }),
  // Item 23 : un banc à la fois (409 sinon) ; rendu tout de suite en_cours.
  lancerBanc: (epreuve: EpreuveBanc) =>
    fetchJSON<ResumeBanc>("/skills/banc", {
      method: "POST",
      body: JSON.stringify(epreuve),
    }),
  bancs: () => fetchJSON<{ bancs: ResumeBanc[] }>("/skills/banc"),
  lireBanc: (id: string) => fetchJSON<Banc>(`/skills/banc/${encodeURIComponent(id)}`),
  // Item 14 : signer avec la cle de l'operateur. Le premier appel rend
  // `approbation_requise` et n'ecrit rien — l'accord se donne dans la file
  // d'Aegis, puis la meme demande se refait.
  signer: (noms: string[]) =>
    fetchJSON<ResultatSignature>("/skills/signer", {
      method: "POST",
      body: JSON.stringify({ noms }),
    }),
  load: (data: { skill_id: string; agent_id: string }) =>
    fetchJSON<Skill>("/skills/load", { method: "POST", body: JSON.stringify(data) }),
  unload: (data: { skill_id: string; agent_id: string }) =>
    fetchJSON<{ status: string }>("/skills/unload", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  statistics: () => fetchJSON<Record<string, number>>("/skills/statistics"),
};
