import { nomDOutil } from "@/features/conversation/orbe-allures";
import type { EtatOperateur } from "@/lib/operateur-etats";

/**
 * Le registre d'activités de l'opérateur.
 *
 * ## L'incident
 *
 * L'opérateur s'arrêtait parfois avant la fin de la tâche. La cause n'était
 * pas le dessin : `use-operateur.ts` relisait à chaque rendu les 200
 * derniers événements, en prenant le premier dont le topic figurait dans une
 * table et dont `horodatage + tenue` n'était pas échu. Trois défauts en
 * découlaient :
 *
 * * une tâche longue qui ne publie rien pendant plus que sa `tenue` (un
 *   benchmark entre deux items, une compaction, un rôle de factory)
 *   retombait au repos alors qu'elle travaillait ;
 * * des événements à fort débit (`qualification.item`, `chat.token`)
 *   évinçaient de la fenêtre de 200 l'événement de début, qui était pourtant
 *   la seule preuve que la tâche courait ;
 * * un événement de fin, par exemple `verification.test.passed`, ne fermait
 *   rien : la posture durait sa `tenue`, qu'elle fût trop courte ou trop
 *   longue.
 *
 * ## Le modèle
 *
 * Une tâche **ouvre** une activité à son début et la **ferme** à sa fin ;
 * elle dure exactement entre les deux. Le registre est tenu à l'arrivée de
 * chaque événement (`appliquerEvenement`, appelé par le store), donc
 * l'éviction du journal ne le touche pas. Seuls les **gestes** — une
 * lecture, une réussite, une alerte — ont une durée fixe, parce qu'ils
 * décrivent un instant.
 *
 * Un événement de fin peut se perdre : processus tué, socket coupée. Chaque
 * activité porte donc un **plafond**, repoussé par tout événement de la même
 * clé, et les sources interrogées (campagne de qualification active,
 * exécutions vivantes, travaux de la Factory) **réconcilient** le registre :
 * une source qui répond « rien d'actif » après le début d'une activité la
 * ferme. Le plafond n'est que le dernier filet.
 *
 * Fonctions pures : aucun accès au temps ni au store, pour que les tests
 * rejouent des heures de benchmark sans attendre.
 */

export type Charge = Record<string, unknown>;

export interface Evenement {
  type: string;
  payload?: Charge;
}

export interface Activite {
  etat: EtatOperateur;
  signal: string;
  /** Plus grand = prend le pas. */
  prio: number;
  debut: number;
  vu: number;
  /** Instant où l'activité cesse d'être crue faute de nouvelles. */
  expire: number;
}

export type Registre = Readonly<Record<string, Activite>>;

export const REGISTRE_VIDE: Registre = Object.freeze({});

const MIN = 60_000;
const H = 60 * MIN;

/** Plafond par défaut d'une activité ouverte dont on n'a plus de nouvelles. */
export const PLAFOND_DEFAUT = 30 * MIN;
/** Le benchmark le plus long mesuré tient en heures ; le plafond ne doit
 *  jamais le couper avant sa fin réelle. */
export const PLAFOND_BENCHMARK = 3 * H;

/**
 * Qui prend le pas sur qui. Les gestes d'alarme passent devant tout, le
 * temps de leur tenue ; une réussite ne dure que quelques secondes, au-dessus
 * d'une activité longue, sans la remplacer.
 */
export const PRIORITE: Record<EtatOperateur, number> = {
  decision: 100,
  ecoute: 95,
  parole: 95,
  alerte: 90,
  defaut: 85,
  debordement: 80,
  reussite: 55,
  lancement: 55,
  tests: 50,
  compaction: 50,
  chargement: 50,
  evolution: 50,
  miseajour: 50,
  verification: 50,
  competence: 50,
  indexation: 50,
  routine: 50,
  delegation: 50,
  lecture: 30,
  ecriture: 30,
  reflexion: 12,
  repos: 0,
};

/** Le rôle d'une Factory — sa responsabilité, pas son nom — donne le geste. */
export const ETAT_DES_ROLES: Record<string, EtatOperateur> = {
  MISSION_PLANNING: "reflexion",
  SPEC_WRITER: "reflexion",
  TEST_DESIGNER: "tests",
  FACTORY_BUILDER: "ecriture",
  CODE_REVIEW: "verification",
  SECURITY_REVIEW: "verification",
  UI_REVIEW: "verification",
  UX_REVIEW: "verification",
  ARCHITECTURE_INTEGRATION_REVIEW: "verification",
  RESOURCE_PERFORMANCE_REVIEW: "verification",
  FAILURE_DIAGNOSIS: "reflexion",
  TARGETED_REPAIR: "ecriture",
  EVIDENCE_AUDIT: "verification",
};

/** Quelle posture pour quel outil, d'après son nom puis son genre ACP.
 *
 *  Un outil inconnu vaut « réflexion » plutôt qu'une posture inventée : on
 *  sait qu'il se passe quelque chose, on ne sait pas quoi, et c'est
 *  exactement ce que cette posture dit. */
export function postureDOutil(nom: string, genre = ""): EtatOperateur {
  const n = nomDOutil(nom).base;
  if (n.includes("delegate")) return "delegation";
  if (n.includes("pytest") || n.includes("vitest") || /(^|[_\s-])tests?($|[_\s-])/.test(n)) return "tests";
  if (n.includes("diff") || n.includes("verify") || n.includes("lint")) return "verification";
  if (n.includes("memory") || n.includes("index")) return "indexation";
  if (n.includes("skill")) return "competence";
  if (n.includes("read") || n.includes("list") || n.includes("search") || n.includes("stat")
      || n.includes("exists") || n.includes("fetch") || n.includes("grep") || n.includes("glob")) return "lecture";
  if (n.includes("write") || n.includes("apply") || n.includes("mkdir") || n.includes("append")
      || n.includes("copy") || n.includes("move") || n.includes("delete") || n.includes("edit")) return "ecriture";
  if (genre === "read" || genre === "search" || genre === "fetch") return "lecture";
  if (genre === "edit" || genre === "delete" || genre === "move") return "ecriture";
  return "reflexion";
}

// ── Le vocabulaire des règles ────────────────────────────────────────

type Cle = string | ((p: Charge) => string);
type Texte = string | ((p: Charge) => string);

interface Regle {
  /** L'état produit. Absent d'une règle qui ne fait que fermer ou rafraîchir. */
  etat?: EtatOperateur;
  /** Présent : activité ouverte (upsert) sous cette clé. Absent : geste. */
  ouvre?: Cle;
  /** Rafraîchit une activité *déjà* ouverte sans en créer une. */
  touche?: Cle;
  /** Geste : sa durée. Activité : son plafond. */
  tenue?: number;
  prio?: number;
  signal?: Texte;
  /** Clés fermées avant tout le reste. Un `*` final désigne un préfixe. */
  ferme?: Cle | Cle[];
  /** Ajuste la règle d'après la charge ; `null` = aucun ajustement. */
  selon?: (p: Charge) => Partial<Regle> | null;
}

const txt = (p: Charge, ...noms: string[]): string => {
  for (const n of noms) {
    const v = p[n];
    if (typeof v === "string" && v) return v;
    if (typeof v === "number" && Number.isFinite(v)) return String(v);
  }
  return "";
};

const id = (p: Charge, ...noms: string[]) => txt(p, ...noms);

/** Les durées d'un geste, mesurées sur l'ancienne table. */
const G = { court: 2500, bref: 3000, moyen: 5000, long: 8000, alarme: 10000, accord: 120_000 } as const;

/**
 * topic → règle. Les noms viennent de `collect_known_topics()` ;
 * `backend/tests/test_table_operateur_pointe_sur_de_vrais_topics.py` lit ce
 * fichier et refuse un topic qui n'existe pas côté backend.
 */
const REGLES: Record<string, Regle> = {
  // ── Fichiers : des gestes, un fichier lu n'a pas de « fin » ──
  "filesystem.read": { etat: "lecture", tenue: G.moyen },
  "filesystem.write": { etat: "ecriture", tenue: G.moyen },
  "filesystem.create": { etat: "ecriture", tenue: G.moyen },
  "filesystem.copy": { etat: "ecriture", tenue: G.moyen },
  "filesystem.move": { etat: "ecriture", tenue: G.moyen },
  "filesystem.delete": { etat: "ecriture", tenue: G.moyen },
  "filesystem.verification_failed": { etat: "defaut", tenue: G.long },
  "filesystem.permission_denied": { etat: "defaut", tenue: G.long },

  // ── Exécution de mission : ouverte au planning, fermée à la fin réelle ──
  "execution.planning": {
    etat: "reflexion", ouvre: (p) => `execution:${id(p, "execution_id")}`, prio: 12, tenue: 6 * H,
    signal: "mission · planification",
  },
  "execution.started": {
    etat: "reflexion", ouvre: (p) => `execution:${id(p, "execution_id")}`, prio: 12, tenue: 6 * H,
    signal: "mission · exécution",
  },
  "execution.task_started": { etat: "lancement", tenue: G.court, signal: "tâche lancée" },
  "execution.task_completed": { etat: "reussite", tenue: G.court, signal: "tâche terminée" },
  "execution.completed": {
    etat: "reussite", tenue: G.moyen, signal: "mission terminée",
    ferme: [(p) => `execution:${id(p, "execution_id")}`, (p) => `accord:execution:${id(p, "execution_id")}`],
  },
  "execution.failed": {
    etat: "alerte", tenue: G.alarme, signal: "mission en échec",
    ferme: [(p) => `execution:${id(p, "execution_id")}`, (p) => `accord:execution:${id(p, "execution_id")}`],
  },
  "execution.interrompue": {
    etat: "defaut", tenue: G.moyen, signal: "mission interrompue",
    ferme: [(p) => `execution:${id(p, "execution_id")}`, (p) => `accord:execution:${id(p, "execution_id")}`],
  },
  // Une pause n'est pas un travail : la figure se pose, la reprise la rouvre.
  "execution.pause": {
    ferme: [(p) => `execution:${id(p, "execution_id")}`, (p) => `accord:execution:${id(p, "execution_id")}`],
  },
  "execution.reprise": {
    etat: "reflexion", ouvre: (p) => `execution:${id(p, "execution_id")}`, prio: 12, tenue: 6 * H,
    signal: "mission reprise", ferme: (p) => `accord:execution:${id(p, "execution_id")}`,
  },
  "execution.retry": { etat: "defaut", tenue: 6000, signal: "nouvelle tentative" },
  "execution.optimized": { etat: "reflexion", tenue: 4000 },
  "execution.waiting_approval": {
    etat: "decision", ouvre: (p) => `accord:execution:${id(p, "execution_id")}`, tenue: PLAFOND_DEFAUT,
    signal: "accord attendu",
  },

  // ── Tâches et workflows ──
  "task.created": { etat: "reflexion", tenue: 4000 },
  "task.started": { etat: "lancement", tenue: G.court },
  "task.update": { etat: "reflexion", tenue: 4000 },
  "task.completed": { etat: "reussite", tenue: G.court },
  "task.failed": { etat: "alerte", tenue: G.alarme },
  "task.cancelled": { etat: "defaut", tenue: G.moyen },
  "workflow.started": {
    etat: "reflexion", ouvre: (p) => `workflow:${id(p, "workflow_id", "id")}`, prio: 12, tenue: 6 * H,
    signal: "automatisme en cours",
  },
  "workflow.completed": { etat: "reussite", tenue: G.moyen, ferme: (p) => `workflow:${id(p, "workflow_id", "id")}` },
  "workflow.failed": { etat: "alerte", tenue: G.alarme, ferme: (p) => `workflow:${id(p, "workflow_id", "id")}` },

  // ── Tests et vérifications : ouverts au « started », fermés au verdict ──
  "verification.test.started": { etat: "tests", ouvre: "verification:tests", tenue: 3 * H, signal: "suite de tests" },
  "verification.test.passed": { etat: "reussite", tenue: G.moyen, ferme: "verification:tests", signal: "tests réussis" },
  "verification.test.failed": { etat: "alerte", tenue: 12_000, ferme: "verification:tests", signal: "tests en échec" },
  "verification.check.started": { etat: "verification", ouvre: "verification:controle", tenue: PLAFOND_DEFAUT, signal: "contrôle en cours" },
  "verification.check.passed": { etat: "reussite", tenue: 4000, ferme: "verification:controle" },
  "verification.check.failed": { etat: "defaut", tenue: 10_000, ferme: "verification:controle" },
  "boucle.tour": {
    etat: "verification", ouvre: "boucle", tenue: PLAFOND_DEFAUT,
    signal: (p) => `boucle de vérification · tour ${id(p, "tour", "numero")}`.trim(),
  },
  "boucle.arret": {
    etat: "reussite", tenue: G.moyen, ferme: "boucle", signal: "boucle terminée",
    selon: (p) => (p.tenu === false ? { etat: "defaut", signal: "boucle arrêtée sans résultat tenu" } : null),
  },

  // ── Benchmark : tant que la campagne court, la figure teste. `item` est
  //    un upsert, pas un rafraîchissement : une page rechargée en cours de
  //    campagne reprend l'activité au premier item reçu. ──
  "qualification.campagne.started": {
    etat: "tests", ouvre: "benchmark:qualification", tenue: PLAFOND_BENCHMARK,
    signal: (p) => `benchmark · ${id(p, "modele")}`.replace(/ · $/, ""),
  },
  "qualification.preparation": { touche: "benchmark:qualification", tenue: PLAFOND_BENCHMARK },
  "qualification.execution.started": {
    etat: "tests", ouvre: "benchmark:qualification", tenue: PLAFOND_BENCHMARK,
    signal: (p) => `benchmark · ${id(p, "benchmark")}`.replace(/ · $/, ""),
  },
  "qualification.item": {
    etat: "tests", ouvre: "benchmark:qualification", tenue: PLAFOND_BENCHMARK,
    signal: (p) => `benchmark · ${id(p, "index")}/${id(p, "total")}`,
  },
  "qualification.execution.completed": { touche: "benchmark:qualification", tenue: PLAFOND_BENCHMARK },
  "qualification.campagne.completed": {
    etat: "reussite", tenue: G.moyen, ferme: "benchmark:qualification", signal: "benchmark terminé",
    selon: (p) => {
      const s = id(p, "statut");
      if (s === "annulee" || s === "interrompue") return { etat: "repos", tenue: 1 };
      if (s === "echouee") return { etat: "alerte", tenue: G.alarme, signal: "benchmark en échec" };
      if (s === "incomplete") return { etat: "defaut", tenue: G.long, signal: "benchmark incomplet" };
      return null;
    },
  },
  "banc.mesure.started": {
    etat: "tests", ouvre: "benchmark:banc", tenue: PLAFOND_BENCHMARK, signal: (p) => (p.genre === "duel" ? "duel de modèles" : "mesure d'un modèle"),
  },
  "banc.epreuve": { etat: "tests", ouvre: "benchmark:banc", tenue: PLAFOND_BENCHMARK, signal: "mesure d'un modèle" },
  "banc.mesure.completed": {
    etat: "reussite", tenue: G.moyen, ferme: "benchmark:banc", signal: "mesure terminée",
    selon: (p) => (p.statut === "echouee" ? { etat: "alerte", tenue: G.alarme, signal: "mesure en panne" }
      : p.statut === "terminee" ? null : { etat: "repos", tenue: 1 }),
  },
  "benchmark.reconnue.started": {
    etat: "tests", ouvre: (p) => `benchmark:reconnue:${id(p, "run_id")}`, tenue: PLAFOND_BENCHMARK,
    signal: (p) => `benchmark · ${id(p, "suite")}`.replace(/ · $/, ""),
  },
  "benchmark.reconnue.progress": {
    etat: "tests", ouvre: (p) => `benchmark:reconnue:${id(p, "run_id")}`, tenue: PLAFOND_BENCHMARK,
    signal: (p) => `benchmark · scénario ${id(p, "index")}`,
  },
  "benchmark.reconnue.completed": {
    etat: "reussite", tenue: G.moyen, ferme: (p) => `benchmark:reconnue:${id(p, "run_id")}`, signal: "benchmark terminé",
    selon: (p) => {
      if (p.statut === "failed") return { etat: "alerte", tenue: G.alarme, signal: "benchmark en échec" };
      if (p.statut === "cancelled") return { etat: "repos", tenue: 1 };
      return null;
    },
  },

  // ── Compaction du contexte : début publié avant l'appel `/compress`,
  //    fin à sa réponse. Avant le début explicite, rien ne la montrait. ──
  "agent.contexte.compression_demarree": {
    etat: "compaction", ouvre: (p) => `compaction:${id(p, "session")}`, tenue: 12 * MIN, signal: "compaction du contexte",
  },
  "agent.contexte.compresse": {
    ferme: (p) => `compaction:${id(p, "session")}`,
    selon: (p) => (p.abouti === false ? { etat: "defaut", tenue: G.long, signal: "compaction non aboutie" } : null),
  },

  // ── Factory : un rôle = une activité, dans le geste de sa responsabilité ──
  "factory.travail.cree": {
    etat: "reflexion", ouvre: (p) => `factory:travail:${id(p, "travail_id")}`, prio: 12, tenue: 6 * H,
    signal: "factory · travail reçu",
  },
  "factory.travail.transition": {
    ferme: (p) => `factory:accord:${id(p, "travail_id")}`,
    selon: (p) => {
      const vers = id(p, "vers");
      const cle = `factory:travail:${id(p, "travail_id")}`;
      if (vers === "COMPLETED") return { etat: "reussite", tenue: G.moyen, ferme: [cle, `factory:role:${id(p, "travail_id")}`], signal: "factory · travail terminé" };
      if (vers === "FAILED") return { etat: "alerte", tenue: G.alarme, ferme: [cle, `factory:role:${id(p, "travail_id")}`], signal: "factory · travail en échec" };
      if (vers === "CANCELLED") return { etat: "defaut", tenue: G.moyen, ferme: [cle, `factory:role:${id(p, "travail_id")}`], signal: "factory · travail annulé" };
      if (vers === "WAITING_APPROVAL" || vers === "BLOCKED") {
        return { etat: "decision", ouvre: `factory:accord:${id(p, "travail_id")}`, tenue: PLAFOND_DEFAUT,
          signal: vers === "BLOCKED" ? "factory · travail bloqué" : "factory · accord attendu" };
      }
      return { etat: "reflexion", ouvre: cle, prio: 12, tenue: 6 * H, signal: `factory · ${vers.toLowerCase() || "transition"}` };
    },
  },
  "factory.role.demarre": {
    etat: "reflexion", prio: 25, tenue: H,
    ouvre: (p) => `factory:role:${id(p, "travail_id")}`,
    signal: (p) => `factory · ${id(p, "role").toLowerCase()}`,
    selon: (p) => ({ etat: ETAT_DES_ROLES[id(p, "role")] ?? "reflexion" }),
  },
  "factory.role.termine": {
    ferme: (p) => `factory:role:${id(p, "travail_id")}`,
    selon: (p) => (id(p, "statut") === "erreur" ? { etat: "defaut", tenue: G.long, signal: `factory · ${id(p, "role").toLowerCase()} en erreur` } : null),
  },

  // ── Outils réels de l'agent : tenus pendant l'appel ──
  "agent.tool.started": {
    ouvre: (p) => `outil:${id(p, "tool_call_id", "name")}`, tenue: 15 * MIN,
    signal: (p) => id(p, "name") || "outil",
    selon: (p) => {
      const etat = postureDOutil(id(p, "name"), id(p, "kind"));
      return { etat, prio: etat === "reflexion" ? PRIORITE.reflexion : PRIORITE.ecriture };
    },
  },
  "agent.tool.completed": {
    ferme: (p) => `outil:${id(p, "tool_call_id", "name")}`,
    selon: (p) => (id(p, "status") === "failed" ? { etat: "defaut", tenue: G.court, signal: `échec : ${id(p, "name") || "outil"}` } : null),
  },
  "agent.progression": {
    etat: "reflexion", tenue: 5000, signal: "l'agent réfléchit",
    selon: (p) => (p.genre === "pensee" ? null : { etat: "ecriture", signal: "l'agent rédige" }),
  },
  "agent.tool_loop.detected": { etat: "defaut", tenue: G.alarme, signal: "boucle d'outils repérée" },
  "delegation.requested": {
    etat: "delegation", ouvre: (p) => `delegation:${id(p, "delegation_id", "task_id", "id")}`, tenue: 30 * MIN, signal: "délégation en cours",
  },
  "delegation.completed": { etat: "reussite", tenue: G.court, ferme: (p) => `delegation:${id(p, "delegation_id", "task_id", "id")}` },

  // ── Vérification humaine ──
  "security.validation.requested": {
    etat: "decision", ouvre: (p) => `accord:${id(p, "approval_id", "request_id", "id")}`, tenue: PLAFOND_DEFAUT, signal: "accord attendu",
  },
  "validation.request": {
    etat: "decision", ouvre: (p) => `accord:${id(p, "approval_id", "request_id", "id")}`, tenue: PLAFOND_DEFAUT, signal: "accord attendu",
  },
  "security.validation.granted": { ferme: (p) => `accord:${id(p, "approval_id", "request_id", "id")}` },
  "security.validation.denied": { ferme: (p) => `accord:${id(p, "approval_id", "request_id", "id")}` },

  // ── Modèles ──
  "model.switch_started": { etat: "chargement", ouvre: "chargement", tenue: 4 * MIN, signal: (p) => `chargement · ${id(p, "model", "modele", "to")}`.replace(/ · $/, "") },
  "model.loaded": { ferme: "chargement" },

  // ── Matériel : un débordement est un état, il se rafraîchit à chaque relevé ──
  "runtime.overloaded": { etat: "debordement", tenue: 20_000 },
  "vram.limit_reached": { etat: "debordement", tenue: 20_000 },
  "runtime.residency_unsatisfiable": { etat: "debordement", tenue: 20_000 },
  "runtime.context_degraded": { etat: "defaut", tenue: 12_000 },
  "runtime.failed": { etat: "alerte", tenue: 12_000 },
  "runtime.unavailable": { etat: "alerte", tenue: 12_000 },
  "cloud.fournisseur_ecarte": { etat: "defaut", tenue: G.long, signal: "fournisseur cloud écarté" },

  // ── Sécurité ──
  "security.permission.denied": { etat: "defaut", tenue: G.long },
  "security.threat.detected": { etat: "alerte", tenue: 12_000 },
  "security.injection.suspected": { etat: "defaut", tenue: G.alarme },

  // ── Assistant ──
  "chat.token": { etat: "reflexion", tenue: G.bref },

  // ── Connaissance et mémoire ──
  "knowledge.indexed": { etat: "indexation", tenue: G.moyen, signal: "indexation" },
  "memory.updated": { etat: "indexation", tenue: G.moyen, signal: "mémoire mise à jour" },
  "memory.deleted": { etat: "indexation", tenue: 4000, signal: "mémoire effacée" },

  // ── Évolution : de l'approbation à la vérification ou au retour arrière ──
  "evolution.triggered": { etat: "evolution", ouvre: "evolution", tenue: PLAFOND_DEFAUT, signal: "évolution déclenchée" },
  "evolution.proposal.created": { etat: "evolution", tenue: 6000, signal: "proposition d'évolution" },
  "evolution.simulated": { etat: "evolution", tenue: 6000, signal: "évolution simulée" },
  "evolution.simulation.completed": { etat: "evolution", tenue: 6000, signal: "simulation terminée" },
  "evolution.approved": { etat: "evolution", ouvre: "evolution", tenue: PLAFOND_DEFAUT, signal: "évolution approuvée" },
  "evolution.applied": { etat: "evolution", ouvre: "evolution", tenue: PLAFOND_DEFAUT, signal: "évolution appliquée · vérification" },
  "evolution.verified": { etat: "reussite", tenue: G.moyen, ferme: "evolution", signal: "évolution vérifiée" },
  "evolution.completed": { etat: "reussite", tenue: G.moyen, ferme: "evolution" },
  "evolution.rolled_back": { etat: "defaut", tenue: G.long, ferme: "evolution", signal: "évolution annulée" },
  "evolution.failed": { etat: "alerte", tenue: G.alarme, ferme: "evolution", signal: "évolution en échec" },
  "evolution.rejected": { ferme: "evolution" },

  // ── Mises à jour ──
  "maj.etape": {
    etat: "miseajour", ouvre: "maj", tenue: PLAFOND_DEFAUT,
    signal: (p) => `mise à jour · ${id(p, "etape", "composant")}`.replace(/ · $/, ""),
  },
  "maj.terminee": { etat: "reussite", tenue: G.moyen, ferme: "maj", signal: "mise à jour terminée" },
  "maj.retour_arriere": { etat: "defaut", tenue: G.long, ferme: "maj", signal: "mise à jour annulée" },

  // ── Routines et briefing ──
  "agent.routine.passage": { etat: "routine", tenue: 6000, signal: "routine en cours" },
  "agent.briefing.pret": { etat: "routine", tenue: 6000, signal: "briefing prêt" },
  "agent.briefing.echec": { etat: "defaut", tenue: G.long, signal: "briefing en échec" },

  // ── Agents de code ──
  "ci.task.started": {
    etat: "reflexion", ouvre: (p) => `ci:${id(p, "task_id", "id")}`, prio: 12, tenue: PLAFOND_DEFAUT, signal: "agent de code",
  },
  "ci.task.completed": { etat: "reussite", tenue: G.court, ferme: (p) => `ci:${id(p, "task_id", "id")}` },
  "ci.task.failed": { etat: "alerte", tenue: G.long, ferme: (p) => `ci:${id(p, "task_id", "id")}` },
  "ohmypi.edit.started": {
    etat: "ecriture", ouvre: (p) => `ohmypi:${id(p, "task_id", "id")}`, tenue: PLAFOND_DEFAUT, signal: "édition en cours",
  },
  "ohmypi.edit.completed": { etat: "reussite", tenue: G.court, ferme: (p) => `ohmypi:${id(p, "task_id", "id")}` },
  "ohmypi.error": { etat: "alerte", tenue: G.long, ferme: (p) => `ohmypi:${id(p, "task_id", "id")}` },

  // ── Compétences ──
  "skill.generated": { etat: "competence", tenue: G.moyen, signal: "compétence générée" },
  "skill.compilation.completed": { etat: "competence", tenue: G.moyen, signal: "compétence compilée" },
};

/** Les topics que la table couvre. */
export const TOPICS_SUIVIS = Object.keys(REGLES);

const _resoudre = (c: Cle | undefined, p: Charge): string | undefined =>
  c === undefined ? undefined : typeof c === "function" ? c(p) : c;

const _texte = (t: Texte | undefined, p: Charge): string | undefined =>
  t === undefined ? undefined : typeof t === "function" ? t(p) : t;

/** Les états qu'un événement peut réellement produire, rôles et outils
 *  compris — pas ceux qu'une table déclare sans que rien ne les atteigne. */
export const ETATS_PRODUITS: ReadonlySet<EtatOperateur> = new Set<EtatOperateur>([
  ...Object.values(REGLES).flatMap((r) => (r.etat && r.etat !== "repos" ? [r.etat] : [])),
  ...Object.values(ETAT_DES_ROLES),
  "tests", "verification", "lecture", "ecriture", "delegation", "indexation", "competence", "reflexion",
  "defaut", "alerte", "reussite",
]);

// ── Le réducteur ─────────────────────────────────────────────────────

function fermer(reg: Record<string, Activite>, cle: string): boolean {
  if (cle.endsWith("*")) {
    const pre = cle.slice(0, -1);
    let change = false;
    for (const k of Object.keys(reg)) if (k.startsWith(pre)) { delete reg[k]; change = true; }
    return change;
  }
  if (cle in reg) { delete reg[cle]; return true; }
  return false;
}

/**
 * Applique un événement au registre. Rend **le même objet** si l'événement
 * ne change rien : le store ne réveille alors personne.
 *
 * Les activités échues sont retirées au passage, pour que le registre ne
 * grossisse pas sur une session de plusieurs jours.
 */
export function appliquerEvenement(registre: Registre, ev: Evenement, maintenant: number): Registre {
  const base = REGLES[ev.type];
  const echues = Object.keys(registre).filter((k) => registre[k].expire <= maintenant);
  if (!base && echues.length === 0) return registre;

  const p = ev.payload ?? {};
  const reg: Record<string, Activite> = { ...registre };
  let change = false;
  for (const k of echues) { delete reg[k]; change = true; }

  if (base) {
    {
      const r: Regle = { ...base, ...(base.selon?.(p) ?? {}) };
      const fermes = r.ferme === undefined ? [] : Array.isArray(r.ferme) ? r.ferme : [r.ferme];
      for (const f of fermes) {
        const cle = _resoudre(f, p);
        if (cle !== undefined && fermer(reg, cle)) change = true;
      }

      const touche = _resoudre(r.touche, p);
      if (touche !== undefined && reg[touche]) {
        reg[touche] = { ...reg[touche], vu: maintenant, expire: maintenant + (r.tenue ?? PLAFOND_DEFAUT) };
        change = true;
      }

      if (r.etat && r.etat !== "repos") {
        const prio = r.prio ?? PRIORITE[r.etat];
        const signal = _texte(r.signal, p) ?? REGLE_SIGNAL_PAR_DEFAUT(ev.type);
        const cle = _resoudre(r.ouvre, p);
        const tenue = r.tenue ?? (cle === undefined ? G.moyen : PLAFOND_DEFAUT);
        if (cle !== undefined) {
          const avant = reg[cle];
          reg[cle] = { etat: r.etat, signal, prio, debut: avant?.debut ?? maintenant, vu: maintenant, expire: maintenant + tenue };
        } else {
          // Un geste n'a qu'une place par état : le même geste se prolonge.
          reg[`geste:${r.etat}`] = { etat: r.etat, signal, prio, debut: maintenant, vu: maintenant, expire: maintenant + tenue };
        }
        change = true;
      }
    }
  }
  return change ? reg : registre;
}

const REGLE_SIGNAL_PAR_DEFAUT = (topic: string) => topic;

// ── Le choix ─────────────────────────────────────────────────────────

/** Ce que disent les lectures interrogées. `vu` est l'instant de la lecture
 *  — c'est lui qui décide si elle contredit une activité plus ancienne. */
export interface SourceActive {
  vu: number;
  actifs: number;
  libelle?: string;
}

export interface Sources {
  qualification?: SourceActive;
  executions?: SourceActive;
  factory?: SourceActive & { attente?: number };
}

export interface Choix {
  etat: EtatOperateur;
  signal: string;
  /** Prochain instant où un candidat échoit : le hook s'y réveille. */
  prochain: number | null;
}

/** Marge laissée à une lecture : une campagne démarrée il y a 2 s peut ne
 *  pas encore figurer dans une lecture plus ancienne que son début. */
const MARGE_RECONCILIATION = 2000;

const RECONCILIATIONS: Array<[keyof Sources, string[]]> = [
  ["qualification", ["benchmark:qualification"]],
  ["executions", ["execution:"]],
  ["factory", ["factory:travail:", "factory:role:"]],
];

/**
 * L'état à afficher. Une source qui répond « rien d'actif » **après** le
 * début d'une activité la dément : c'est l'événement de fin perdu qu'aucun
 * plafond n'attrape à temps.
 */
export function choisirEtat(registre: Registre, sources: Sources, maintenant: number): Choix {
  const candidats: Array<{ etat: EtatOperateur; signal: string; prio: number; vu: number; expire: number | null }> = [];

  const dementi = (cle: string, a: Activite): boolean => {
    for (const [src, prefixes] of RECONCILIATIONS) {
      const s = sources[src];
      if (!s || s.actifs > 0 || s.vu < a.debut + MARGE_RECONCILIATION) continue;
      if (prefixes.some((p) => (p.endsWith(":") ? cle.startsWith(p) : cle === p))) return true;
    }
    return false;
  };

  for (const [cle, a] of Object.entries(registre)) {
    if (a.expire <= maintenant || dementi(cle, a)) continue;
    candidats.push({ etat: a.etat, signal: a.signal, prio: a.prio, vu: a.vu, expire: a.expire });
  }

  const q = sources.qualification;
  if (q && q.actifs > 0) {
    candidats.push({ etat: "tests", signal: q.libelle ?? "benchmark en cours", prio: PRIORITE.tests, vu: q.vu, expire: null });
  }
  const e = sources.executions;
  if (e && e.actifs > 0) {
    candidats.push({ etat: "reflexion", signal: "exécution en cours", prio: PRIORITE.reflexion, vu: e.vu, expire: null });
  }
  const f = sources.factory;
  if (f && f.actifs > 0) {
    candidats.push({ etat: "reflexion", signal: `factory · ${f.actifs} travail${f.actifs > 1 ? "aux" : ""} en cours`, prio: PRIORITE.reflexion, vu: f.vu, expire: null });
  }
  if (f && (f.attente ?? 0) > 0) {
    candidats.push({ etat: "decision", signal: "factory · accord attendu", prio: PRIORITE.decision, vu: f.vu, expire: null });
  }

  const prochain = candidats.reduce<number | null>(
    (m, c) => (c.expire !== null && (m === null || c.expire < m) ? c.expire : m), null);

  if (candidats.length === 0) return { etat: "repos", signal: "aucune activité signalée", prochain };
  candidats.sort((a, b) => b.prio - a.prio || b.vu - a.vu);
  const c = candidats[0];
  return { etat: c.etat, signal: c.signal, prochain };
}
