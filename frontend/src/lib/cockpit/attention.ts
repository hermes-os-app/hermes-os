/** « À votre attention » — ce qui demande un humain, et pourquoi (2026-10-08).
 *
 *  Une fonction pure de ce que les routes ont rendu : aucune sévérité n'est
 *  inventée, chacune découle d'une règle écrite ici et testée dans
 *  `attention.test.ts`.
 *
 *  * **CRITIQUE** — quelque chose est cassé maintenant : sous-système en
 *    panne, runtime actif hors service, menace non traitée, VRAM au-delà du
 *    seuil critique du ResourceManager.
 *  * **ACTION** — rien n'avance sans vous : une autorisation Aegis en
 *    attente, une exécution suspendue sur un accord.
 *  * **ALERTE** — un résultat ou un état qui ment peut-être : succès
 *    contredit par le disque, exécution interrompue, échec, harnais
 *    dégradé, flux temps réel coupé.
 *  * **INFO** — utile à savoir, rien à faire tout de suite.
 *
 *  **Déduplication.** Chaque élément porte une clé de corrélation. Une
 *  approbation Aegis et l'exécution qui l'attend sont *un* élément : la
 *  relation vient de `approbations_liees` (backend) ou de
 *  `approbation_en_attente.id`, jamais d'une ressemblance de texte. */

import type { ApprobationAegis } from "@/types/hermes";
import type { ExecutionSituation, SituationCockpit } from "@/types/cockpit";
import type { HarnaisDTO, SecurityStatusDTO } from "@/services/client";
import type { RecensementSante, LectureRuntime } from "@/lib/cockpit/etats";
import type { LecturePression } from "@/lib/cockpit/pression";

export type Severite = "critique" | "action" | "alerte" | "info";

export const ORDRE_SEVERITE: Record<Severite, number> = { critique: 0, action: 1, alerte: 2, info: 3 };

export const LIBELLE_SEVERITE: Record<Severite, string> = {
  critique: "Critique",
  action: "Action requise",
  alerte: "Alerte",
  info: "Info",
};

/** SODIUM : glacier = décision humaine, gold = attention, alarm = problème. */
export const TEINTE_SEVERITE: Record<Severite, string> = {
  critique: "var(--hermes-alarm)",
  action: "var(--hermes-glacier)",
  alerte: "var(--hermes-gold)",
  info: "var(--hermes-muted)",
};

/** Où mène l'action d'un élément — une navigation, jamais une mutation.
 *  Les seules actions mutantes du Cockpit (approuver, refuser) passent par
 *  les mutations existantes, derrière Aegis. */
export type Cible =
  | { genre: "execution"; id: string; mode: "mission" | "objectif" }
  | { genre: "vue"; vue: string; param?: string | null };

export interface ElementAttention {
  cle: string;
  severite: Severite;
  quoi: string;
  pourquoi: string;
  contexte?: string;
  origine: string;
  action: { libelle: string; cible: Cible };
  /** Présent quand l'élément peut se décider ici (approuver / refuser). */
  approbation?: ApprobationAegis;
  /** L'exécution reliée, quand la relation est prouvée par identifiant. */
  execution?: string;
  /** Horodatage de la source, pour trier à sévérité égale. */
  quand?: string | null;
}

export interface EntreesAttention {
  approbations?: ApprobationAegis[];
  situation?: SituationCockpit;
  sante?: RecensementSante | null;
  pression?: LecturePression;
  runtimes?: LectureRuntime[];
  harnais?: HarnaisDTO;
  securite?: SecurityStatusDTO;
  fluxConnecte?: boolean;
  /** Le flux a-t-il déjà été ouvert une fois ? Au tout premier rendu, la
   *  socket n'est pas encore connectée : ce n'est pas une coupure. */
  fluxDejaOuvert?: boolean;
}

const versExecution = (e: ExecutionSituation): Cible => ({ genre: "execution", id: e.id, mode: e.mode });
const titreCourt = (t: string, n = 90) => {
  const propre = t.replace(/^Interpreted goal:\s*/i, "").replace(/\s+/g, " ").trim();
  return propre.length > n ? `${propre.slice(0, n).trimEnd()}…` : propre;
};
export { titreCourt };

function num(v: unknown): number {
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

export function deriverAttention(e: EntreesAttention): ElementAttention[] {
  const items = new Map<string, ElementAttention>();
  const poser = (i: ElementAttention) => {
    const avant = items.get(i.cle);
    if (!avant || ORDRE_SEVERITE[i.severite] < ORDRE_SEVERITE[avant.severite]) items.set(i.cle, i);
  };

  const s = e.situation;
  const liees = s?.approbations_liees ?? {};
  const toutes = s ? [...s.travail.actives, ...s.travail.interrompues, ...s.travail.preparation, ...s.travail.recentes] : [];
  const parId = new Map(toutes.map((x) => [x.id, x]));

  // ── Autorisations Aegis ──
  const enAttente = (e.approbations ?? []).filter((a) => a.status === "pending" && !a.expired);
  for (const a of enAttente) {
    const execId = liees[a.id];
    const exec = execId ? parId.get(execId) : undefined;
    poser({
      cle: exec ? `execution:${exec.id}` : `approbation:${a.id}`,
      severite: "action",
      quoi: "Autorisation Aegis requise",
      pourquoi: a.reason || "action soumise à validation humaine",
      contexte: [a.description, exec ? `pour « ${titreCourt(exec.titre, 60)} »` : null].filter(Boolean).join(" — "),
      origine: `Aegis · ${a.action_type} · demandée par ${a.requesting_agent}`,
      action: exec ? { libelle: "Ouvrir l'exécution", cible: versExecution(exec) } : { libelle: "Ouvrir les approbations", cible: { genre: "vue", vue: "governance" } },
      approbation: a,
      execution: exec?.id,
      quand: a.created_at,
    });
  }
  const idsEnAttente = new Set(enAttente.map((a) => a.id));

  if (s) {
    // ── Exécutions suspendues sur un accord absent de la file Aegis ──
    for (const x of s.travail.actives) {
      if (x.phase !== "attente_approbation") continue;
      const a = x.approbation_en_attente;
      if (a && idsEnAttente.has(a.id)) continue; // déjà posé ci-dessus, sous la même clé
      poser({
        cle: `execution:${x.id}`,
        severite: "action",
        quoi: "Exécution suspendue sur un accord",
        pourquoi: a?.reason || x.raison || "un accord humain est attendu",
        contexte: titreCourt(x.titre),
        origine: `${x.mode === "objectif" ? "Objectif" : "Mission"} · vue d'exécution`,
        action: { libelle: "Ouvrir l'exécution", cible: versExecution(x) },
        execution: x.id,
        quand: a?.created_at ?? x.demarre_le,
      });
    }
    // ── Budget dépassé sur une exécution vivante ──
    for (const x of s.travail.actives) {
      const b = x.budget;
      if (!b || b.consomme_s === null || b.consomme_s <= b.budget_s) continue;
      poser({
        cle: `budget:${x.id}`,
        severite: "alerte",
        quoi: "Budget de temps dépassé",
        pourquoi: `${Math.round(b.consomme_s / 60)} min consommées pour ${Math.round(b.budget_s / 60)} min allouées`,
        contexte: titreCourt(x.titre),
        origine: "vue d'exécution · budget",
        action: { libelle: "Ouvrir l'exécution", cible: versExecution(x) },
        execution: x.id,
        quand: x.demarre_le,
      });
    }
    // ── Interrompues : actives pour le backend, portées par personne ──
    for (const x of s.travail.interrompues) {
      poser({
        cle: `execution:${x.id}`,
        severite: "alerte",
        quoi: "Exécution interrompue",
        pourquoi: "connue comme active, mais aucune marche de ce processus ne la porte — elle n'avancera plus seule",
        contexte: `${titreCourt(x.titre, 70)} · ${x.progression.terminees}/${x.progression.total} tâches${x.tache ? ` · arrêtée sur « ${titreCourt(x.tache.titre, 40)} »` : ""}`,
        origine: `${x.mode === "objectif" ? "Objectif" : "Mission"} · phase interrompue`,
        action: { libelle: "Reprendre ou annuler", cible: versExecution(x) },
        execution: x.id,
        quand: x.demarre_le ?? x.cree_le,
      });
    }
    // ── Résultats récents qui ne tiennent pas ──
    for (const x of s.travail.recentes) {
      if (x.phase === "terminee" && x.qualite === "contredite") {
        poser({
          cle: `execution:${x.id}`,
          severite: "alerte",
          quoi: "Terminée, mais le disque contredit le succès",
          pourquoi: x.verification?.summary ? `vérification : ${x.verification.summary}` : "la vérification du dossier a échoué",
          contexte: titreCourt(x.titre),
          origine: "verification.py · comparaison avant/après",
          action: { libelle: "Voir le résultat", cible: versExecution(x) },
          execution: x.id,
          quand: x.fini_le,
        });
      } else if (x.phase === "terminee" && x.qualite === "non_mesuree" && x.projet) {
        poser({
          cle: `execution:${x.id}`,
          severite: "info",
          quoi: "Terminée, résultat non vérifié",
          pourquoi: x.verification?.mesure_impossible ? "le dossier lié n'a pas pu être lu" : "aucune vérification enregistrée pour ce dossier",
          contexte: titreCourt(x.titre),
          origine: "vue d'exécution · qualité",
          action: { libelle: "Voir le résultat", cible: versExecution(x) },
          execution: x.id,
          quand: x.fini_le,
        });
      } else if (x.phase === "echouee") {
        const r = x.recuperation[0];
        poser({
          cle: `execution:${x.id}`,
          severite: "alerte",
          quoi: "Exécution échouée",
          pourquoi: r ? (r.remede || r.raison || r.cause || "cause non classée") : (x.raison || "cause inconnue"),
          contexte: `${titreCourt(x.titre, 70)}${r ? ` · « ${titreCourt(r.titre, 40)} »` : ""}`,
          origine: r?.cause ? `runs.taxonomie · ${r.cause}` : "vue d'exécution",
          action: { libelle: "Voir la reprise", cible: versExecution(x) },
          execution: x.id,
          quand: x.fini_le,
        });
      }
    }
  }

  // ── Santé ──
  const sante = e.sante;
  if (sante) {
    const pannes = sante.problemes.filter((p) => p.statut === "UNHEALTHY");
    const degrades = sante.problemes.filter((p) => p.statut === "DEGRADED");
    if (pannes.length) {
      poser({
        cle: "sante:panne",
        severite: "critique",
        quoi: `${pannes.length} sous-système${pannes.length > 1 ? "s" : ""} en panne`,
        pourquoi: pannes.map((p) => p.message ? `${p.nom} (${p.message})` : p.nom).join(", "),
        origine: "/system/health",
        action: { libelle: "Ouvrir la santé", cible: { genre: "vue", vue: "system" } },
      });
    }
    if (degrades.length) {
      poser({
        cle: "sante:degrade",
        severite: "alerte",
        quoi: `${degrades.length} sous-système${degrades.length > 1 ? "s" : ""} dégradé${degrades.length > 1 ? "s" : ""}`,
        pourquoi: degrades.map((p) => p.nom).join(", "),
        origine: "/system/health",
        action: { libelle: "Ouvrir la santé", cible: { genre: "vue", vue: "system" } },
      });
    }
  }

  // ── Runtime ──
  for (const r of e.runtimes ?? []) {
    if (r.actif && (r.sante === "en défaut" || r.cycle === "arrêté" || r.cycle === "erreur")) {
      poser({
        cle: `runtime:${r.nom}`,
        severite: "critique",
        quoi: "Moteur des modèles indisponible",
        pourquoi: `${r.nom} : cycle ${r.cycle}, santé ${r.sante}`,
        origine: "/runtimes",
        action: { libelle: "Ouvrir le moteur", cible: { genre: "vue", vue: "runtime" } },
      });
    } else if (r.actif && r.repli) {
      poser({
        cle: `runtime:${r.nom}`,
        severite: "alerte",
        quoi: "Moteur de secours en service",
        pourquoi: `${r.nom} est le moteur actif, et c'est celui de secours`,
        origine: "/runtimes",
        action: { libelle: "Ouvrir le moteur", cible: { genre: "vue", vue: "runtime" } },
      });
    }
  }

  // ── Ressources ──
  const p = e.pression;
  if (p) {
    if (p.vram.niveau === "critique") {
      poser({
        cle: "ressource:vram",
        severite: "critique",
        quoi: "VRAM au seuil critique",
        pourquoi: p.chaine.join(" → ") || `${Math.round(p.vram.pct ?? 0)} %`,
        origine: "ResourceManager · seuil critique",
        action: { libelle: "Ouvrir les ressources", cible: { genre: "vue", vue: "runtime", param: "ressources" } },
      });
    } else if (p.vram.niveau === "elevee") {
      poser({
        cle: "ressource:vram",
        severite: "info",
        quoi: "Pression VRAM élevée",
        pourquoi: p.chaine.join(" → ") || `${Math.round(p.vram.pct ?? 0)} %`,
        contexte: p.resident ? "attendu tant qu'un modèle est résident : un seul modèle tient à la fois sur cette carte" : undefined,
        origine: "ResourceManager · seuil d'alerte",
        action: { libelle: "Ouvrir les ressources", cible: { genre: "vue", vue: "runtime", param: "ressources" } },
      });
    }
    if (p.temperature.depasse) {
      poser({
        cle: "ressource:temperature",
        severite: "alerte",
        quoi: "GPU au-dessus du seuil thermique",
        pourquoi: `${Math.round(p.temperature.bord!)} °C au bord${p.temperature.jonction !== null ? `, ${Math.round(p.temperature.jonction)} °C à la jonction` : ""} — seuil ${p.temperature.alerte} °C`,
        origine: "ResourceManager · seuil thermique",
        action: { libelle: "Ouvrir les ressources", cible: { genre: "vue", vue: "runtime", param: "ressources" } },
      });
    }
    if (p.ram && (p.ram.niveau === "critique" || p.ram.niveau === "elevee")) {
      poser({
        cle: "ressource:ram",
        severite: p.ram.niveau === "critique" ? "critique" : "alerte",
        quoi: p.ram.niveau === "critique" ? "RAM au seuil critique" : "RAM élevée",
        pourquoi: `${Math.round(p.ram.pct)} % occupés`,
        origine: "ResourceManager",
        action: { libelle: "Ouvrir les ressources", cible: { genre: "vue", vue: "runtime", param: "ressources" } },
      });
    }
  }

  // ── Sécurité ──
  const sec = e.securite;
  if (sec) {
    const nonTraitees = num((sec.threats as Record<string, unknown> | undefined)?.unmitigated);
    if (nonTraitees > 0) {
      poser({
        cle: "securite:menaces",
        severite: "critique",
        quoi: `${nonTraitees} menace${nonTraitees > 1 ? "s" : ""} non traitée${nonTraitees > 1 ? "s" : ""}`,
        pourquoi: "SecurityEngine les a détectées sans mitigation enregistrée",
        origine: "/security/status",
        action: { libelle: "Ouvrir la sécurité", cible: { genre: "vue", vue: "security" } },
      });
    }
    const violations = num(sec.trust?.total_violations) + num((sec.isolation as Record<string, unknown> | undefined)?.total_violations);
    if (violations > 0) {
      poser({
        cle: "securite:violations",
        severite: "alerte",
        quoi: `${violations} violation${violations > 1 ? "s" : ""} de politique`,
        pourquoi: "comptées par le moteur de confiance et l'isolation",
        origine: "/security/status",
        action: { libelle: "Ouvrir la sécurité", cible: { genre: "vue", vue: "security" } },
      });
    }
  }

  // ── Harnais et flux ──
  if (e.harnais && !e.harnais.pret) {
    poser({
      cle: "harnais",
      severite: "alerte",
      quoi: "Harnais en mode jetable",
      pourquoi: e.harnais.explication || "Hermes Agent repart sans mémoire à chaque tâche",
      origine: "/system/harnais",
      action: { libelle: "Ouvrir l'agent", cible: { genre: "vue", vue: "cerveau" } },
    });
  }
  if (e.fluxConnecte === false && e.fluxDejaOuvert) {
    poser({
      cle: "flux",
      severite: "alerte",
      quoi: "Flux temps réel coupé",
      pourquoi: "l'écran se relit de temps en temps : une approbation peut mettre jusqu'à 15 s à paraître",
      origine: "WebSocket /ws",
      action: { libelle: "Ouvrir les événements", cible: { genre: "vue", vue: "runtime", param: "evenements" } },
    });
  }

  return [...items.values()].sort(
    (a, b) => ORDRE_SEVERITE[a.severite] - ORDRE_SEVERITE[b.severite] || (b.quand ?? "").localeCompare(a.quand ?? ""),
  );
}
