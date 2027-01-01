/** Lectures d'état du Cockpit — des comptes, jamais des verdicts inventés.
 *
 *  Tout ici est une fonction pure de ce que le backend a rendu, testée
 *  dans `etats.test.ts`. Le Cockpit ne décide rien : il compte, nomme et
 *  dit ce qu'il ne sait pas. */

import type { AgentStatus, SubsystemHealth, RuntimeInfo } from "@/types/hermes";
import type { DisqueDTO } from "@/services/client";

// ── Agents ──────────────────────────────────────────────

/** Les états de `backend/agents/agent_models.py::AgentStatus`, chacun sous
 *  son nom. Le Cockpit rangeait tout ce qui n'était ni occupé, ni prêt, ni
 *  en démarrage sous « hors ligne » : un agent en échec et un agent en
 *  pause se lisaient pareil, et un agent en reprise passait pour éteint. */
export const ETATS_AGENT: readonly { cle: AgentStatus; libelle: string; teinte: string }[] = [
  { cle: "BUSY", libelle: "Occupés", teinte: "var(--hermes-steel)" },
  { cle: "READY", libelle: "Prêts", teinte: "var(--hermes-arc)" },
  { cle: "STARTING", libelle: "Démarrage", teinte: "var(--hermes-sodium)" },
  { cle: "RECOVERING", libelle: "En reprise", teinte: "var(--hermes-gold)" },
  { cle: "PAUSED", libelle: "En pause", teinte: "var(--hermes-gold)" },
  { cle: "FAILED", libelle: "En échec", teinte: "var(--hermes-alarm)" },
  { cle: "STOPPING", libelle: "Arrêt en cours", teinte: "var(--hermes-dim)" },
  { cle: "STOPPED", libelle: "Arrêtés", teinte: "var(--hermes-dim)" },
  { cle: "COMPLETED", libelle: "Terminés", teinte: "var(--hermes-dim)" },
  { cle: "CREATED", libelle: "Créés", teinte: "var(--hermes-dim)" },
];

export interface RepartitionAgents {
  total: number;
  /** Prêts ou occupés : ceux à qui une tâche peut être confiée. */
  disponibles: number;
  /** Seuls les états présents, dans l'ordre de `ETATS_AGENT`. */
  etats: { cle: string; libelle: string; teinte: string; n: number }[];
  /** Un statut que le backend aurait ajouté depuis : compté sous son nom. */
  inconnus: { cle: string; n: number }[];
}

export function repartirAgents(statuts: readonly string[]): RepartitionAgents {
  const compte = new Map<string, number>();
  for (const s of statuts) compte.set(s, (compte.get(s) ?? 0) + 1);
  const connus = new Set<string>(ETATS_AGENT.map((e) => e.cle));
  return {
    total: statuts.length,
    disponibles: (compte.get("READY") ?? 0) + (compte.get("BUSY") ?? 0),
    etats: ETATS_AGENT.filter((e) => compte.has(e.cle)).map((e) => ({ ...e, n: compte.get(e.cle) ?? 0 })),
    inconnus: [...compte.entries()].filter(([k]) => !connus.has(k)).map(([cle, n]) => ({ cle, n })),
  };
}

// ── Santé ───────────────────────────────────────────────

export interface RecensementSante {
  total: number;
  sains: number;
  degrades: number;
  enPanne: number;
  /** Sans accesseur de télémétrie (`silent` de `/system/health`) : ni sain
   *  ni en panne — on ne sait pas, et ce n'est pas un incident. */
  nonInstrumentes: number;
  /** Les seuls noms qui méritent un regard : dégradés et en panne. */
  problemes: { nom: string; statut: "DEGRADED" | "UNHEALTHY"; message?: string }[];
}

export function recenserSante(sous: Record<string, SubsystemHealth> | undefined): RecensementSante | null {
  if (!sous) return null;
  const r: RecensementSante = { total: 0, sains: 0, degrades: 0, enPanne: 0, nonInstrumentes: 0, problemes: [] };
  for (const [nom, s] of Object.entries(sous)) {
    r.total += 1;
    if (s.status === "HEALTHY") r.sains += 1;
    else if (s.status === "NOT_INSTRUMENTED") r.nonInstrumentes += 1;
    else if (s.status === "UNHEALTHY") { r.enPanne += 1; r.problemes.push({ nom, statut: "UNHEALTHY", message: s.message }); }
    else { r.degrades += 1; r.problemes.push({ nom, statut: "DEGRADED", message: s.message }); }
  }
  r.problemes.sort((a, b) => (a.statut === b.statut ? a.nom.localeCompare(b.nom) : a.statut === "UNHEALTHY" ? -1 : 1));
  return r;
}

/** « 20 sains · 0 en panne · 13 non instrumentés » — jamais « 100 % » quand
 *  une partie n'est pas mesurée. Les dégradés n'apparaissent que s'il y en a. */
export function libelleCouverture(r: RecensementSante): string {
  const parts = [`${r.sains} sains`];
  if (r.degrades) parts.push(`${r.degrades} dégradé${r.degrades > 1 ? "s" : ""}`);
  parts.push(`${r.enPanne} en panne`);
  if (r.nonInstrumentes) parts.push(`${r.nonInstrumentes} non instrumenté${r.nonInstrumentes > 1 ? "s" : ""}`);
  return parts.join(" · ");
}

// ── Runtimes ────────────────────────────────────────────

/** Trois questions distinctes qu'un seul mot « healthy » confondait :
 *  le runtime est-il démarré (cycle de vie), la sonde le dit-elle sain
 *  (santé), a-t-il servi une tâche (mesure). */
export interface LectureRuntime {
  nom: string;
  cycle: "démarré" | "arrêté" | "démarrage" | "erreur" | string;
  sante: "saine" | "en défaut" | "non mesurée";
  actif: boolean;
  repli: boolean;
  /** `null` tant qu'aucune tâche réelle n'est passée par ce runtime. */
  fiabilite: number | null;
  executions: number | null;
}

const CYCLE: Record<string, string> = {
  started: "démarré", stopped: "arrêté", starting: "démarrage", error: "erreur",
  AVAILABLE: "démarré", UNAVAILABLE: "arrêté", DEGRADED: "démarré",
};

export function lireRuntime(r: RuntimeInfo): LectureRuntime {
  const sondeSaine = r.health ? (r.health.status === "started" || r.health.status === "AVAILABLE") : null;
  return {
    nom: r.name,
    cycle: CYCLE[r.status] ?? r.status,
    // `healthy` vient de la sonde de l'adaptateur ; `health` n'existe
    // qu'après une tâche. Ni l'un ni l'autre : on ne sait pas.
    sante: r.health ? (sondeSaine ? "saine" : "en défaut") : r.healthy === true ? "saine" : r.healthy === false ? "en défaut" : "non mesurée",
    actif: !!r.is_active,
    repli: !!r.is_fallback,
    fiabilite: r.metrics ? r.metrics.reliability : null,
    executions: r.metrics ? r.metrics.total_executions : null,
  };
}

// ── Disques ─────────────────────────────────────────────

/** Le nom à montrer pour un disque : le volume qu'il porte, pas son bus.
 *
 *  « NVMe donc Système » nommait « Système » n'importe quel NVMe — un
 *  second disque de jeux aurait reçu le même nom. Le système, c'est la
 *  partition montée sur `/` ; un disque sans elle prend son point de
 *  montage, puis son étiquette, puis son nom de périphérique. */
export function nomDisque(d: DisqueDTO): { nom: string; racine: boolean; montage: string | null } {
  const racine = d.partitions.find((p) => p.monte_sur === "/");
  if (racine) return { nom: "Système", racine: true, montage: "/" };
  const montees = d.partitions.filter((p) => p.monte_sur);
  if (montees.length === 1) {
    const p = montees[0];
    return { nom: p.etiquette || p.monte_sur!, racine: false, montage: p.monte_sur };
  }
  const etiquettes = d.partitions.map((p) => p.etiquette).filter((e): e is string => !!e);
  if (etiquettes.length === 1) return { nom: etiquettes[0], racine: false, montage: montees[0]?.monte_sur ?? null };
  return { nom: d.nom, racine: false, montage: montees[0]?.monte_sur ?? null };
}
