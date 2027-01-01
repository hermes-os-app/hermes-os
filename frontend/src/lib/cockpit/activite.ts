/** « Activité récente » — les événements qui changent la situation.
 *
 *  Le canal `/ws` rend des trames `{type, payload, timestamp}` : ni
 *  identifiant, ni source, ni sévérité (`backend/core/event_hub.py::
 *  Event.to_dict`). L'ancien « Bus d'événements » affichait pourtant
 *  `e.source` et une pastille de `e.severity` — deux champs toujours
 *  vides — au-dessus d'une colonne de `system.metrics`.
 *
 *  Ici, rien n'est déduit qui ne soit dans la trame : le domaine vient du
 *  préfixe du sujet, le texte du `payload` (le journal d'exécution écrit
 *  déjà des phrases), la tonalité du verbe du sujet ou du `niveau` que le
 *  journal a posé. Le lien suit l'identifiant que la trame porte. */

import type { SystemEvent } from "@/types/hermes";
import type { Cible } from "@/lib/cockpit/attention";

export type Tonalite = "normale" | "attention" | "probleme";

export interface LigneActivite {
  cle: string;
  quand: string;
  domaine: string;
  texte: string;
  sujet: string;
  tonalite: Tonalite;
  cible: Cible | null;
}

/** Domaines retenus, par préfixe. Ce qui n'y figure pas reste dans le flux
 *  complet du Runtime Center (mémoire, messages, jetons de chat…). */
const DOMAINES: [string, string][] = [
  ["execution.journal", "exécution"],
  ["mission.", "mission"],
  ["execution.", "exécution"],
  ["approval.", "approbation"],
  ["validation.", "approbation"],
  ["security.", "sécurité"],
  ["policy.denied", "sécurité"],
  ["agent.permission.", "sécurité"],
  ["filesystem.permission_denied", "sécurité"],
  ["filesystem.verification_failed", "validation"],
  ["runtime.", "runtime"],
  ["routing.fallback", "routage"],
  ["routing.failed", "routage"],
  ["routing.decision_failed", "routage"],
  ["model.loaded", "modèle"],
  ["model.unloaded", "modèle"],
  ["model.switch_completed", "modèle"],
  ["vram.", "ressources"],
  ["resource.", "ressources"],
  ["cloud.", "cloud"],
  ["boucle.arret", "agent"],
  ["workspace.", "workspace"],
  ["project.", "workspace"],
];

/** Du journal d'exécution, seules les entrées qui décident ou concluent :
 *  les appels d'outils (des centaines par mission) restent dans la vue
 *  d'exécution. */
const GENRES_JOURNAL = new Set(["plan", "routage", "bascule", "aegis", "attente", "reprise", "resultat", "erreur", "test"]);

const PROBLEME = /(failed|denied|violation|threat|injection|limit_reached|unavailable|egress_held|rejected|refusee|error)/;
const ATTENTION = /(waiting|paused|retry|fallback|expired|timeout|unverified|non_mesuree|sans_filet|requested|suspected|budget_depasse|arret|overloaded|warning)/;

function chaine(v: unknown): string {
  return typeof v === "string" ? v : "";
}

export function domaineDe(sujet: string): string | null {
  for (const [p, d] of DOMAINES) if (sujet.startsWith(p)) return d;
  return null;
}

export function lireEvenement(e: SystemEvent, rang = 0): LigneActivite | null {
  const sujet = e.type ?? "";
  const domaine = domaineDe(sujet);
  if (!domaine) return null;
  const p = (e.payload ?? {}) as Record<string, unknown>;

  let texte = "";
  let niveau = "";
  if (sujet === "execution.journal") {
    if (!GENRES_JOURNAL.has(chaine(p.genre))) return null;
    texte = chaine(p.titre);
    niveau = chaine(p.niveau);
  } else {
    texte = chaine(p.titre) || chaine(p.title) || chaine(p.description) || chaine(p.reason) || chaine(p.message) || chaine(p.detail);
  }

  const tonalite: Tonalite = niveau === "error" || PROBLEME.test(sujet) ? "probleme"
    : niveau === "warning" || ATTENTION.test(sujet) ? "attention" : "normale";

  const goal = chaine(p.goal_id);
  const execution = chaine(p.execution) || goal || chaine(p.mission_id);
  let cible: Cible | null = null;
  if (execution) cible = { genre: "execution", id: execution, mode: goal || execution.startsWith("goal_") ? "objectif" : "mission" };
  else if (domaine === "approbation") cible = { genre: "vue", vue: "governance" };
  else if (domaine === "sécurité") cible = { genre: "vue", vue: "security" };
  else if (domaine === "runtime" || domaine === "ressources" || domaine === "modèle") cible = { genre: "vue", vue: "runtime", param: "ressources" };
  else if (domaine === "workspace") cible = { genre: "vue", vue: "workspace" };

  return {
    cle: `${e.timestamp}:${sujet}:${rang}`,
    quand: e.timestamp,
    domaine,
    texte: texte.replace(/\s+/g, " ").trim(),
    sujet,
    tonalite,
    cible,
  };
}

export function activiteSignificative(evenements: readonly SystemEvent[], limite = 12): LigneActivite[] {
  const lignes: LigneActivite[] = [];
  for (let i = 0; i < evenements.length && lignes.length < limite; i++) {
    const l = lireEvenement(evenements[i], i);
    if (l) lignes.push(l);
  }
  return lignes;
}
