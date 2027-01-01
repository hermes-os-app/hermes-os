/** Les mots de la Garde (2026-12-23) : « full », « event_hub » ou « ruff_format_check » s'y lisaient tels quels.
 *  L'identifiant exact reste au survol (`title`) : c'est lui qu'on cherche dans un journal ou une configuration. */

const NIVEAUX_CLAIRS: Record<string, { nom: string; effet: string }> = {
  low: { nom: "Prudent", effet: "Tout ce qui modifie quelque chose te demande." },
  medium: { nom: "Modéré", effet: "Écrire, copier et vérifier passent seuls ; supprimer, déplacer et toucher aux secrets te demandent." },
  high: { nom: "Large", effet: "Tout ce qui n'est pas dans la liste « toujours à toi » passe seul." },
  full: { nom: "Autonome", effet: "Comme Large. La liste « toujours à toi » te demande encore, à tous les niveaux." },
};
export const nomNiveau = (n: string | null | undefined): string => (n ? NIVEAUX_CLAIRS[n]?.nom ?? n : "non lu");
export const effetNiveau = (n: string, repli = ""): string => NIVEAUX_CLAIRS[n]?.effet ?? repli;

const ACTIONS: Record<string, string> = {
  acquisition_dependances: "Installer des dépendances", autonomous_goal_execute: "Lancer un objectif",
  cloud_inference: "Utiliser un modèle en ligne", data_migration: "Modifier la base de données", deployment: "Mettre en ligne",
  desktop_preference: "Changer un réglage du bureau", desktop_read: "Lire un réglage du bureau",
  envoi_cloud: "Envoyer vers un service en ligne", factory_integration: "Intégrer un travail de l'Atelier",
  file_copy: "Copier un fichier", file_delete: "Supprimer un fichier", file_move: "Déplacer un fichier",
  file_read: "Lire un fichier", file_write: "Écrire un fichier", git_critical: "Réécrire l'historique git",
  git_operation: "Utiliser git", mission_execute: "Démarrer une mission", network_call: "Contacter un site",
  network_major: "Ouvrir le réseau", omarchy_read: "Lire un réglage Omarchy", omarchy_write: "Modifier un réglage Omarchy", cockpit_action: "Agir dans Hermes OS",
  amelioration_autonome: "Laisser Hermes s'améliorer seul la nuit",
  reglage_appris: "Appliquer un réglage appris", routine_agent: "Activer une routine", secret_modification: "Modifier un secret",
  skill_candidate: "Proposer une compétence", skill_install: "Installer une compétence", skill_sign: "Signer une compétence",
  sortie_etiquetee: "Faire sortir une donnée étiquetée", system_command: "Lancer une commande système",
  system_config: "Changer la configuration", verification_run: "Vérifier un projet", web_search: "Chercher sur le web",
};
/** Une catégorie qu'Aegis ajoutera demain reste lisible sans attendre cette table. */
const lisible = (id: string) => { const m = id.replace(/[_-]+/g, " ").trim(); return m ? m[0].toUpperCase() + m.slice(1) : "Sans nom"; };
export const nomAction = (categorie: string): string => ACTIONS[categorie] ?? lisible(categorie);

const SOUS_SYSTEMES: Record<string, string> = {
  event_hub: "Diffusion des événements", system_event_bus: "Événements système", event_dispatcher: "Tri des événements",
  runtime_event_bus: "Événements des modèles", resource_manager: "Places sur la carte", runtime_orchestrator: "Ordre des modèles",
  runtime_intelligence: "Choix du moteur", model_intelligence: "Choix du modèle", recovery_engine: "Reprise après panne",
  task_executor: "Tâches", execution_engine: "Exécution", execution_controller: "Contrôle de l'exécution",
  mission_executor: "Missions", mission_planner: "Préparation des missions",
  security_engine: "Aegis", agent_supervisor: "Surveillance des agents", collaboration: "Travail à plusieurs agents",
  conversation_manager: "Conversations", explainability: "Explication des choix", memory_manager: "Mémoire",
  evolution_engine: "Améliorations proposées", skill_distributor: "Compétences", code_intelligence: "Lecture du code",
  tool_platform: "Outils", workspace_manager: "Dossiers de projet", benchmark_suite: "Bancs d'essai",
  qualification: "Qualification des modèles", system_monitor: "Mesures de la machine", ohmypi: "Oh My Pi", omarchy: "Omarchy",
};
export const nomSousSysteme = (id: string): string => SOUS_SYSTEMES[id] ?? lisible(id);

const CONTROLES: Record<string, string> = {
  npm_build: "Construction du projet web", npm_test: "Tests du projet web", ruff: "Erreurs Python (ruff)",
  ruff_format_check: "Mise en forme Python", pytest: "Tests Python", mypy: "Types Python (mypy)", tsc: "Types TypeScript",
};
export const nomControle = (id: string): string => CONTROLES[id] ?? lisible(id);

const FAMILLES_CONTROLE: Record<string, string> = { build: "Construction", lint: "Style", test: "Tests", typecheck: "Types" };
export const nomFamille = (id: string): string => FAMILLES_CONTROLE[id] ?? lisible(id);

/** À quoi sert un service, en une ligne : « Decide » ne dit rien à qui cherche ce qu'il peut éteindre. */
const ROLES_SERVICES: Record<string, string> = {
  backend: "Tout passe par lui.", frontend: "Ce que tu regardes.", embedding: "Retrouve tes souvenirs et tes documents.",
  resume: "Résume les longues conversations.", decide: "Choisit qui répond à une demande.",
  laya: "Ancien aiguilleur, gardé en réserve.", hermes_agent: "La page web de Hermes Agent.",
  hermes_agent_desktop: "La fenêtre de Hermes Agent.", comfyui: "Fabrique les images et les vidéos.",
};
export const roleService = (id: string): string => ROLES_SERVICES[id] ?? "";

const RESULTATS: Record<string, string> = {
  success: "réussi", approved: "accordé", allowed: "autorisé", failed: "échec", failure: "échec", error: "échec",
  denied: "refusé", refused: "refusé", rejected: "refusé", blocked: "bloqué", pending: "en attente", cancelled: "annulé",
  timeout: "trop long", timed_out: "trop long", running: "en cours", completed: "terminé", skipped: "passé",
};
export const nomResultat = (r: string | null | undefined): string => (r ? RESULTATS[r.toLowerCase()] ?? r.replace(/_/g, " ") : "non noté");
export const resultatBon = (r: string | null | undefined): boolean => ["success", "approved", "allowed", "completed"].includes(String(r ?? "").toLowerCase());

export function nomEtatMoteur(s: string | null | undefined): { mot: string; ton?: "ok" | "a" } {
  const k = String(s ?? "").toLowerCase();
  if (k === "started" || k === "available" || k === "running") return { mot: "prêt", ton: "ok" };
  if (k === "error" || k === "unavailable") return { mot: "indisponible", ton: "a" };
  return { mot: k === "stopped" ? "arrêté" : k === "registered" || k === "idle" ? "au repos" : k ? k.replace(/_/g, " ") : "non lu" };
}

const JOURS: Record<string, string> = { "*": "tous les jours", "1-5": "du lundi au vendredi", "0,6": "le week-end", "6,0": "le week-end", "1": "le lundi", "2": "le mardi", "3": "le mercredi", "4": "le jeudi", "5": "le vendredi", "6": "le samedi", "0": "le dimanche", "7": "le dimanche" };
/** « 0 5 * * * » se lit « tous les jours à 05:00 ». Un horaire plus savant reste tel quel : mal le traduire serait pire. */
export function horaireLisible(cron: string | null | undefined): string {
  const m = /^(\d{1,2}) (\d{1,2}) \* \* (\S+)$/.exec((cron ?? "").trim());
  const jours = m && JOURS[m[3]];
  return m && jours ? `${jours} à ${m[2].padStart(2, "0")}:${m[1].padStart(2, "0")}` : cron ? `horaire ${cron}` : "horaire inconnu";
}
export const CHOIX_JOURS = (["*", "1-5", "0,6", "1", "2", "3", "4", "5", "6", "0"] as const).map((id) => ({ id, label: JOURS[id][0].toUpperCase() + JOURS[id].slice(1) }));
export const cronDe = (heure: string, jours: string): string => { const [h, m] = heure.split(":"); return `${Number(m)} ${Number(h)} * * ${jours}`; };
