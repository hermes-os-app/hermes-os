import { API_BASE, fetchJSON } from "./base";
import type { RoleFactoryModeleDTO } from "./studio";
import { enc } from "./executions";

// ── Software Factory (`/factory`) ────────────────────────────────────
// La base est la source de vérité : ces types recopient les dicts du
// store (`backend/factory/store.py`), rien n'est calculé côté interface.

export type EtatFactory =
  | "RECEIVED" | "TRIAGED" | "SPECIFIED" | "PLANNED" | "BUILDING" | "VERIFYING"
  | "REVIEWING" | "NEEDS_REPAIR" | "AUDITING" | "WAITING_APPROVAL"
  | "COMPLETED" | "FAILED" | "BLOCKED" | "PAUSED" | "CANCELLED";

export interface ConditionFactory { nom: string; ok: boolean; detail: string }

export interface DecisionFactory {
  issue: string;
  raison: string;
  origine: string;
  escalade: string[];
  conditions: ConditionFactory[];
}

/** Un travail tel que la liste le rend. Sa demande, son plan, ses critères et son diff ne sont que dans sa fiche
 *  (`DetailTravailFactory`) : la liste est relue toutes les 5 à 30 s et pesait 1,9 Mo avec eux. */
export interface TravailFactory {
  id: string;
  titre: string;
  projet_id: string;
  workspace: string;
  statut: EtatFactory;
  etat_avant_blocage: string;
  raison_blocage: string;
  detail_blocage: string;
  cycle: number;
  reprises: number;
  max_reprises: number;
  approbation_id: string;
  checkpoint: string;
  version: number;
  cree_le: number;
  modifie_le: number;
  fini_le: number | null;
  changements: {
    verification?: { created?: string[]; modified?: string[]; deleted?: string[] } | null;
    qualite?: string;
    echec?: string;
    rapport?: string;
    /** L'essai réel du livrable (Factory v4, `essai_reel.py`), lancé dans le conteneur sans réseau. */
    essai_reel?: {
      ran: boolean;
      genre?: string;
      resume?: string;
      requetes?: { methode: string; chemin: string; code: number | null }[];
      defauts?: string[];
    } | null;
  } | null;
  decision: DecisionFactory | null;
  en_cours: boolean;
  /** Rangé par l'opérateur, et rien n'a bougé depuis. Absent d'un serveur d'avant le 2026-12-23. */
  archive?: boolean;
  transitions_permises: EtatFactory[];
}

export interface InterventionFactory {
  id: string;
  travail_id: string;
  cycle: number;
  role: string;
  tentative: number;
  statut: string;
  verdict: string;
  findings: { n: number; texte: string; emplacement: string; bloquant: boolean }[];
  sortie: string;
  raison: string;
  mission_id: string;
  modele: string;
  contexte: {
    profil?: string; plafond_profil?: number; budget_estime?: number; utilise_estime?: number;
    inclus?: string[]; omis?: string[]; facultatifs_absents?: string[]; estimation?: boolean;
    /** Fenêtre chargée, socle de l'agent (instructions + schémas d'outils) et part occupée avant la réponse. */
    fenetre?: number; socle_jetons?: number; socle_mesure?: boolean; part_de_fenetre?: number;
    /** Ce que le rôle a réellement fait, lu dans le journal d'exécution. */
    activite?: { appels?: number; echecs?: number; lectures?: number; outils?: Record<string, number> };
    /** Le modèle de fenêtre double engagé à la place de celui du rôle (le prompt ne tenait pas). */
    modele_engage?: string;
  };
  erreur: string;
  debut: number;
  fin: number | null;
}

/** Cinq lignes lues dans la base : fait, testé, non vérifié, à décider, ensuite. */
export interface BilanFactory { fait: string; teste: string; non_verifie: string; a_decider: string; ensuite: string }
/** Une étape servie par un autre modèle que celui attendu. */
export interface RemplacementFactory { role: string; attendu: string; servi: string; raison: string }
export interface ConfianceFactory { niveau: "haute" | "moyenne" | "basse" | "non jugé"; passes: number; sur: number; manques: string[] }

export interface DetailTravailFactory extends TravailFactory {
  remplacements?: RemplacementFactory[];
  /** Ce que la spécification laisse à trancher. */
  questions?: string[];
  confiance?: ConfianceFactory;
  bilan?: BilanFactory;
  demande: string;
  specification: string;
  criteres: string[] | null;
  contraintes: string[] | null;
  plan: { id: string; titre: string; objectif: string; depend_de: string[]; livrables: string[]; validation: string }[] | null;
  validations: { critere: string; commande: string; attendu: string }[] | null;
  applicabilite: Record<string, { role: string; requis: boolean; raison: string }> | null;
  changements: (TravailFactory["changements"] & {
    diff?: string; suite_de?: string; jumeau?: string;
    rendu?: { texte?: string; captures?: { fichier: string; vue?: string }[] };
  }) | null;
  historique: { de: string; vers: string; raison: string; detail: string; cle: string; le: number }[];
  interventions: InterventionFactory[];
}

export interface RoleFactory {
  id: string;
  responsabilite: string;
  declenchement: string;
  etat: EtatFactory;
  type_tache: string;
  role_routage: string;
  role_qualification: string;
  profil_contexte: string;
  permissions: string;
  segments_obligatoires: string[];
  segments_facultatifs: string[];
  sortie: string;
  revue: boolean;
}

export interface NouveauTravailFactory {
  titre: string;
  demande: string;
  projet_id: string;
  criteres?: string[];
  contraintes?: string[];
  demarrer?: boolean;
  /** Sur sa propre branche, fusionnée au clic. Absent : oui dès que le projet a déjà du code. */
  sur_branche?: boolean | null;
  /** `toujours` : le plan se montre avant le code ; `questions` : seulement si une décision revient à l'opérateur. */
  plan?: "jamais" | "questions" | "toujours";
  rapide?: boolean;
  /** Cadrer, construire, une relecture : par défaut ; `false` : le parcours complet. */
  court?: boolean;
}

/** Une proposition de demande : ce que le modèle a ajouté (`suppositions`), perdu (`oublies`) et ce que toi seul tranches (`questions`). */
export interface DemandeReecriteFactory {
  success: boolean; error?: string; modele: string; titre: string; demande: string; criteres: string[];
  suppositions: string[]; oublies: string[]; nature: string; ampleur: string;
  questions: { question: string; reponses: string[] }[];
}

export interface PlanValideFactory {
  reponses?: string;
  taches?: { id?: string; titre: string; objectif?: string }[];
  criteres?: string[];
  accords?: string[];
  remontrer?: boolean;
}
export interface CommentaireFactory { texte: string; fichier?: string; ligne?: number; extrait?: string }
export interface SuiteFactory { demande?: string; commentaires?: CommentaireFactory[]; rapide?: boolean }
export interface ProgrammationFactory {
  id: string; titre: string; demande: string; projet_id: string; heure: string; jours: number[];
  rapide: boolean; actif: boolean; dernier: string; travail: string; raison: string;
}
export interface FicheProjetFactory { projet_id: string; texte: string; maj?: number | null; refus: unknown[] }
export interface TicketsFactory { depot: string; raison: string; tickets: { numero: number; titre: string; url: string; demande: string }[] }

/** Une erreur réparée que la Factory propose de retenir comme piège ; l'opérateur décide. */
export interface PiegeProposeDTO {
  id: string;
  signature: string;
  etat: "proposee" | "activee" | "rejetee";
  occurrences: number;
  travaux: string[];
  fichiers: string[];
  premier_exemple: string;
}

/** Un réglage de conduite que l'auto-réglage propose d'après la télémétrie ; `propose: null` = constat, sans changement. */
export interface PropositionConduiteDTO {
  id: string;
  chemin: string[];
  actuel: number | null;
  propose: number | null;
  raison: string;
  mesure: Record<string, unknown>;
  etat: "en_attente" | "appliquee" | "rejetee";
  decide_le: number | null;
}

export interface EssaiFactory {
  id: string;
  genre: string;
  cible: string;
  avant: unknown;
  apres: unknown;
  raison: string;
  etat: "a_l_essai" | "adopte" | "retire" | "annule";
  runs: unknown[];
  verdict?: string;
}

export interface AmeliorationsFactory {
  actif: boolean;
  essais: EssaiFactory[];
  journal: { le: number; evenement: string }[];
}

export interface LeconFactory {
  id: string;
  role: string;
  portee: string;
  texte: string;
  source: string;
  etat: "active" | "archivee";
  usages: number;
  raison_archive?: string;
}

export interface EntreeFileFactory {
  id: string;
  titre: string;
  statut: string;
  origine: "jarvis" | "operateur" | "banc";
  entree_le: number;
  rang: number | null;
}

export interface ApercuFactory {
  ok?: boolean;
  actif?: boolean;
  genre?: "statique" | "api" | "node";
  url?: string;
  raison?: string;
  inactif_depuis_s?: number;
  arret_apres_s?: number;
}

export interface DiffFactory {
  branche?: string;
  vers?: string;
  base?: string;
  statut: string;
  fichiers: { fichier: string; ajouts: number | null; retraits: number | null }[];
  patch: string;
  tronque?: boolean;
}

export interface FusionFactory {
  fusionne: boolean;
  commit?: string;
  branche?: string;
  raison?: string;
  conflits?: string[];
}

export const factoryClient = {
  /** Les appels de modèle consignés (proposition 11) : synthèse par rôle et modèle, et les appels d'un travail. */
  telemetrie: (travail = "", jours = 14) =>
    fetchJSON<{ synthese: Record<string, unknown>[]; appels: Record<string, unknown>[] }>(
      `/factory/telemetrie?travail=${encodeURIComponent(travail)}&jours=${jours}`,
    ),
  conduite: () =>
    fetchJSON<{ conduite: Record<string, unknown>; propositions: PropositionConduiteDTO[] }>("/factory/conduite"),
  appliquerConduite: (id: string) =>
    fetchJSON<PropositionConduiteDTO>(`/factory/conduite/propositions/${encodeURIComponent(id)}/appliquer`, {
      method: "POST",
    }),
  rejeterConduite: (id: string) =>
    fetchJSON<{ id: string; etat: string }>(`/factory/conduite/propositions/${encodeURIComponent(id)}/rejeter`, {
      method: "POST",
    }),
  piegesProposes: () => fetchJSON<{ propositions: PiegeProposeDTO[] }>("/factory/pieges/propositions"),
  activerPiege: (id: string, conseil: string) =>
    fetchJSON<PiegeProposeDTO>(`/factory/pieges/propositions/${encodeURIComponent(id)}/activer`, {
      method: "POST",
      body: JSON.stringify({ conseil }),
    }),
  rejeterPiege: (id: string) =>
    fetchJSON<PiegeProposeDTO>(`/factory/pieges/propositions/${encodeURIComponent(id)}/rejeter`, { method: "POST" }),
  /** Le modèle effectif de chaque rôle (override compris) — même forme que
   *  `/system/roles`, pour que l'onglet Personnalisation les édite pareil. */
  modelesDesRoles: () =>
    fetchJSON<{ roles: RoleFactoryModeleDTO[] }>("/factory/roles/modeles"),
  assignerModele: (role: string, model: string) =>
    fetchJSON<{ role: string; model: string }>(`/factory/roles/${encodeURIComponent(role)}/modele`, {
      method: "POST",
      body: JSON.stringify({ model }),
    }),
  retablirModele: (role: string) =>
    fetchJSON<{ role: string; efface: boolean }>(`/factory/roles/${encodeURIComponent(role)}/modele`, {
      method: "DELETE",
    }),
  roles: () => fetchJSON<{ max_reprises: number; roles: RoleFactory[] }>("/factory/roles"),
  etat: () =>
    fetchJSON<{ par_etat: Record<EtatFactory, number>; actifs: number; en_cours: string[]; total: number }>(
      "/factory/etat",
    ),
  lister: () => fetchJSON<TravailFactory[]>("/factory/travaux"),
  detail: (id: string) => fetchJSON<DetailTravailFactory>(`/factory/travaux/${enc(id)}`),
  reecrireLaDemande: (d: { demande: string; titre?: string; projet_id?: string; reponses?: string }) =>
    fetchJSON<DemandeReecriteFactory>("/factory/demande/reecrire", { method: "POST", body: JSON.stringify(d) }),
  creer: (d: NouveauTravailFactory) =>
    fetchJSON<TravailFactory>("/factory/travaux", { method: "POST", body: JSON.stringify(d) }),
  // Une route écrite par action : `test_pas_de_backend_orphelin` lit ces
  // chemins littéralement.
  demarrer: (id: string) =>
    fetchJSON<{ lance: boolean; travail: TravailFactory }>(`/factory/travaux/${enc(id)}/demarrer`, { method: "POST" }),
  annuler: (id: string) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/annuler`, { method: "POST" }),
  estimation: (projetId = "") =>
    fetchJSON<EstimationFactory>(`/factory/estimation${projetId ? `?projet_id=${enc(projetId)}` : ""}`),
  /** Retire un travail terminé de la liste ; le workspace n'est pas touché. */
  supprimer: (id: string) => fetchJSON<{ supprime: string }>(`/factory/travaux/${enc(id)}`, { method: "DELETE" }),
  nettoyer: (statuts: string[]) =>
    fetchJSON<{ supprimes: string[]; gardes: { id: string; raison: string }[] }>("/factory/travaux/nettoyer", {
      method: "POST",
      body: JSON.stringify({ statuts }),
    }),
  debloquer: (id: string, note: string) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/debloquer`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  relireApprobation: (id: string) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/approbation`, { method: "POST" }),
  pauser: (id: string) =>
    fetchJSON<TravailFactory & { pause_demandee: boolean }>(`/factory/travaux/${enc(id)}/pause`, { method: "POST" }),
  reprendre: (id: string) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/reprendre`, { method: "POST" }),
  validerPlan: (id: string, d: PlanValideFactory) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/plan`, { method: "POST", body: JSON.stringify(d) }),
  dire: (id: string, texte: string) =>
    fetchJSON<{ recue: boolean; quand: string }>(`/factory/travaux/${enc(id)}/dire`, { method: "POST", body: JSON.stringify({ texte }) }),
  suite: (id: string, d: SuiteFactory) =>
    fetchJSON<TravailFactory>(`/factory/travaux/${enc(id)}/suite`, { method: "POST", body: JSON.stringify(d) }),
  deuxVersions: (d: NouveauTravailFactory & { premiere: string; seconde: string }) =>
    fetchJSON<{ travaux: TravailFactory[] }>("/factory/travaux/deux-versions", { method: "POST", body: JSON.stringify(d) }),
  urlCapture: (id: string, n: number) => API_BASE + `/factory/travaux/${enc(id)}/captures/${n}`,
  programmations: () => fetchJSON<{ programmations: ProgrammationFactory[] }>("/factory/programmations"),
  programmer: (d: { titre: string; demande: string; projet_id: string; heure: string; jours: number[]; rapide?: boolean }) =>
    fetchJSON<ProgrammationFactory>("/factory/programmations", { method: "POST", body: JSON.stringify(d) }),
  basculerProgrammation: (id: string, actif: boolean) =>
    fetchJSON<ProgrammationFactory>(`/factory/programmations/${enc(id)}/interrupteur`, { method: "POST", body: JSON.stringify({ actif }) }),
  supprimerProgrammation: (id: string) =>
    fetchJSON<{ supprimee: string }>(`/factory/programmations/${enc(id)}`, { method: "DELETE" }),
  ficheProjet: (projetId: string) => fetchJSON<FicheProjetFactory>(`/factory/fiches/${enc(projetId)}`),
  ecrireFiche: (projetId: string, texte: string) =>
    fetchJSON<FicheProjetFactory>(`/factory/fiches/${enc(projetId)}`, { method: "PUT", body: JSON.stringify({ texte }) }),
  tickets: (projetId: string) => fetchJSON<TicketsFactory>(`/factory/tickets/${enc(projetId)}`),
  rapport: (id: string) => fetchJSON<RapportFactory>(`/factory/travaux/${enc(id)}/rapport`),
  // Aperçu du livrable (Factory v4, C4/E1) : site servi en lecture seule, app en conteneur sans réseau, arrêtée après 15 min.
  demarrerApercu: (id: string) =>
    fetchJSON<ApercuFactory>(`/factory/travaux/${enc(id)}/apercu`, { method: "POST" }),
  etatApercu: (id: string) => fetchJSON<ApercuFactory>(`/factory/travaux/${enc(id)}/apercu`),
  arreterApercu: (id: string) =>
    fetchJSON<{ arrete: boolean }>(`/factory/travaux/${enc(id)}/apercu`, { method: "DELETE" }),
  /** Contenu servi par l'aperçu (l'iframe charge ces URL ; les fonctions ne servent qu'à les écrire une fois). */
  urlApercuSite: (id: string, chemin = "") => API_BASE + `/factory/travaux/${enc(id)}/apercu/site/${chemin}`,
  urlApercuApp: (id: string, chemin = "") => API_BASE + `/factory/travaux/${enc(id)}/apercu/app/${chemin}`,
  // Dépôt existant (A4/E2) : diff de la branche du travail, fusion au clic, refus motivé.
  // F/G : amélioration autonome, coupée par défaut ; chaque changement s'annule d'un clic.
  ameliorations: () => fetchJSON<AmeliorationsFactory>(`/factory/ameliorations`),
  basculerAmeliorations: (actif: boolean) =>
    fetchJSON<AmeliorationsFactory>(`/factory/ameliorations/interrupteur`, { method: "POST", body: JSON.stringify({ actif }) }),
  annulerAmelioration: (id: string) =>
    fetchJSON<EssaiFactory>(`/factory/ameliorations/${enc(id)}/annuler`, { method: "POST" }),
  // I2/I3 : les leçons apprises, archivables et réactivables (jamais supprimées).
  lecons: () => fetchJSON<LeconFactory[]>(`/factory/lecons`),
  changerEtatLecon: (id: string, etat: "active" | "archivee") =>
    fetchJSON<LeconFactory>(`/factory/lecons/${enc(id)}/etat`, { method: "POST", body: JSON.stringify({ etat }) }),
  // H4 : les travaux qui attendent leur tour, et leur ordre modifiable à la main.
  fileFactory: () => fetchJSON<EntreeFileFactory[]>(`/factory/file`),
  reordonnerFile: (ordre: string[]) =>
    fetchJSON<EntreeFileFactory[]>(`/factory/file`, { method: "POST", body: JSON.stringify({ ordre }) }),
  diffTravail: (id: string) => fetchJSON<DiffFactory>(`/factory/travaux/${enc(id)}/diff`),
  fusionner: (id: string) =>
    fetchJSON<FusionFactory>(`/factory/travaux/${enc(id)}/fusionner`, { method: "POST" }),
  refuserFusion: (id: string, motif: string) =>
    fetchJSON<{ refuse: boolean; raison?: string }>(`/factory/travaux/${enc(id)}/refuser`, {
      method: "POST",
      body: JSON.stringify({ motif }),
    }),
  depuisPhrase: (phrase: string, projetId = "") =>
    fetchJSON<TravailFactory>("/factory/travaux/depuis-phrase", {
      method: "POST",
      body: JSON.stringify({ phrase, projet_id: projetId }),
    }),
  programmes: () => fetchJSON<ProgrammeFactory[]>("/factory/programmes"),
  programme: (id: string) => fetchJSON<ProgrammeFactory>(`/factory/programmes/${enc(id)}`),
  creerProgramme: (d: { titre: string; demande: string; projet_id: string; jalons: JalonSaisi[] }) =>
    fetchJSON<ProgrammeFactory>("/factory/programmes", { method: "POST", body: JSON.stringify(d) }),
  proposerJalons: (id: string) =>
    fetchJSON<ProgrammeFactory>(`/factory/programmes/${enc(id)}/proposer`, { method: "POST" }),
  validerProgramme: (id: string, jalons?: JalonSaisi[]) =>
    fetchJSON<ProgrammeFactory>(`/factory/programmes/${enc(id)}/valider`, {
      method: "POST",
      body: JSON.stringify({ jalons: jalons ?? null }),
    }),
  reprendreProgramme: (id: string) =>
    fetchJSON<ProgrammeFactory>(`/factory/programmes/${enc(id)}/reprendre`, { method: "POST" }),
  annulerProgramme: (id: string) =>
    fetchJSON<ProgrammeFactory>(`/factory/programmes/${enc(id)}/annuler`, { method: "POST" }),
};

/** Rapport d'un travail, relu de la base (`backend/factory/rapport.py`). La
 *  paire `succes` + `qualite` voyage ensemble : `succes` seul a déjà menti. */
export interface RapportFactory {
  travail_id: string;
  titre: string;
  statut: EtatFactory;
  termine: boolean;
  succes: boolean;
  qualite: "non_mesuree" | "partielle" | "verifiee" | "contredite";
  raison: string;
  duree_totale_s: number;
  duree_roles_s: number;
  cycles: number;
  reprises: number;
  max_reprises: number;
  fichiers: { crees: string[]; modifies: string[]; supprimes: string[] };
  tests: Record<string, unknown> | null;
  modeles: Record<string, number>;
  interventions: { role: string; cycle: number; statut: string; verdict: string; modele: string; duree_s: number }[];
  findings_ouverts: string[];
  decisions: { de: string; vers: string; raison: string; detail: string; le: number }[];
  lecons: string[];
  /** Remarques non bloquantes des revues du dernier cycle. */
  suggestions: string[];
  cout: {
    par_role: Record<string, {
      interventions: number; duree_s: number; appels: number; echecs: number; part_de_fenetre_max: number; bascule: boolean;
    }>;
    appels: number; echecs: number; pannes: number;
  };
}

/** Médianes de travaux terminés comparables — des faits persistés ; `travaux` vaut 0 sans historique. */
export interface EstimationFactory {
  travaux: number;
  projet_id: string;
  duree_mediane_s?: number;
  cycles_median?: number;
  taux_reussite?: number;
  duree_par_role_s?: Record<string, number>;
  /** Le temps médian des travaux réussis de chaque parcours ; sans `duree_s`, trop peu d'exemples. */
  parcours?: Record<"court" | "complet", { travaux: number; duree_s?: number }>;
}

export interface JalonSaisi { titre: string; demande: string; criteres?: string[] }

export interface JalonFactory extends JalonSaisi {
  n: number;
  criteres: string[];
  travail_id: string;
  statut: "a_faire" | "en_cours" | "termine" | "echoue";
}

export interface ProgrammeFactory {
  id: string;
  titre: string;
  demande: string;
  projet_id: string;
  workspace: string;
  statut: "propose" | "en_cours" | "bloque" | "termine" | "annule";
  raison: string;
  jalons: JalonFactory[];
  cree_le: number;
  modifie_le: number;
  fini_le: number | null;
}
