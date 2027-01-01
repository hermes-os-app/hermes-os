import type { ExecutionSummary } from "@/types/hermes";
import type { ResumeExecution } from "@/types/execution";
import type { ProjectDTO, TravailFactory } from "@/services/client";
import { estEssai } from "@/lib/projets";
import { pluriel } from "@/lib/noms";
import { titreClair } from "./noms";
import { verdictDe, type Verdict } from "./verdict";

/** Une ligne du Registre. Trois sortes de travaux passés cohabitent, sans doublon :
 *  - `long` : un travail de la Factory (la chaîne complète) ;
 *  - `petit` : une mission ou un objectif d'Hermes Agent, lancé seul ;
 *  - `tache` : une exécution de tâche du moteur (planificateur), pilotable en pause/reprise/annulation.
 *  Les missions de rôle d'un travail long (`[UX_REVIEW] …`) ne sont PAS des lignes : ce sont les exécutions de ce
 *  travail, relues dans son panneau — les compter ferait trois « travaux » d'un seul. */
export interface LigneRegistre {
  cle: string;
  genre: "long" | "petit" | "tache";
  id: string;
  titre: string;
  meta: string;
  projet: string;
  /** `null` : pas de verdict de preuve disque (une tâche du moteur dit son état, pas une vérification). */
  verdict: Verdict | null;
  etat: string;
  dureeS: number | null;
  /** Fin (ou dernière modification) en millisecondes ; 0 si inconnue. */
  quand: number;
  vivant: boolean;
  /** Laissé par un banc ou un essai de la Factory : caché par défaut, comme dans les menus de projets (B8). */
  essai: boolean;
}

export const ROLE_DE_TRAVAIL = /^\[[A-Z][A-Z_]+\]\s/;

const nomDe = (chemin: string) => chemin.split(/[\\/]/).filter(Boolean).pop() ?? chemin;

export function lignesRegistre(
  travaux: TravailFactory[],
  missions: ResumeExecution[],
  taches: ExecutionSummary[],
  projets: ProjectDTO[],
): LigneRegistre[] {
  const nomProjet = new Map(projets.map((p) => [p.id, p.name]));
  const longs: LigneRegistre[] = travaux.map((t) => ({
    cle: `long:${t.id}`, genre: "long", id: t.id, titre: t.titre,
    meta: `long${t.cycle > 1 ? ` · ${pluriel(t.cycle, "passage")}` : ""}${t.reprises ? ` · ${pluriel(t.reprises, "réparation")}` : ""}`,
    projet: nomProjet.get(t.projet_id) ?? nomDe(t.workspace ?? ""),
    verdict: verdictDe(t), etat: t.statut,
    dureeS: t.fini_le ? Math.max(0, t.fini_le - t.cree_le) : null,
    quand: (t.fini_le ?? t.modifie_le ?? t.cree_le) * 1000,
    vivant: t.statut !== "COMPLETED" && t.statut !== "FAILED" && t.statut !== "CANCELLED",
    essai: estEssai({ root_path: `${t.workspace ?? ""}/` }),
  }));
  const petits: LigneRegistre[] = missions
    .filter((m) => !ROLE_DE_TRAVAIL.test(m.titre))
    .map((m) => {
      const fin = m.fini_le ? Date.parse(m.fini_le) : 0;
      const debut = m.cree_le ? Date.parse(m.cree_le) : 0;
      const verdict: Verdict = m.phase === "echouee" || m.phase === "annulee" ? "echoue"
        : m.qualite === "verifiee" ? "verifie" : m.qualite === "partielle" ? "partiel"
        : m.qualite === "contredite" ? "contredit" : "non_mesure";
      return {
        cle: `petit:${m.id}`, genre: "petit" as const, id: m.id, titre: titreClair(m.titre || m.id),
        meta: `${m.mode === "objectif" ? "objectif" : "petit"}${m.taches ? ` · ${pluriel(m.taches, "tâche")}` : ""}`,
        projet: m.projet ? nomDe(m.projet) : "", verdict, etat: m.phase,
        dureeS: fin && debut ? Math.max(0, (fin - debut) / 1000) : null,
        quand: fin || debut, vivant: m.vivant, essai: estEssai({ root_path: `${m.projet ?? ""}/` }),
      };
    });
  const sousTaches: LigneRegistre[] = taches.map((e) => ({
    cle: `tache:${e.execution_id}`, genre: "tache", id: e.execution_id, titre: e.user_goal || e.execution_id.slice(0, 20),
    meta: `tâche · ${e.report ? `${e.report.completed_tasks}/${e.report.total_tasks}` : "en cours"}`,
    projet: "", verdict: null, etat: e.state,
    dureeS: e.report ? e.report.duration_ms / 1000 : null, quand: 0, vivant: e.is_active, essai: false,
  }));
  return [...longs, ...petits, ...sousTaches].sort((a, b) => b.quand - a.quand);
}

export type FiltreVerdict = "tous" | Verdict;
export type FiltreGenre = "tous" | "long" | "petit" | "tache";

export function filtrer(lignes: LigneRegistre[], verdict: FiltreVerdict, genre: FiltreGenre, recherche: string): LigneRegistre[] {
  const q = recherche.trim().toLowerCase();
  return lignes.filter((l) =>
    (verdict === "tous" || l.verdict === verdict) &&
    (genre === "tous" || l.genre === genre) &&
    (!q || `${l.titre} ${l.projet} ${l.id} ${l.meta}`.toLowerCase().includes(q)));
}

/** La frise : un carré par travail, un jour par colonne, les jours sans travail omis. */
export function friseParJour(lignes: LigneRegistre[], jours = 14): { jour: string; carres: LigneRegistre[] }[] {
  const par = new Map<string, LigneRegistre[]>();
  for (const l of lignes) {
    if (!l.quand) continue;
    const d = new Date(l.quand);
    const cle = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    par.set(cle, [...(par.get(cle) ?? []), l]);
  }
  return [...par.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-jours).map(([jour, carres]) => ({ jour, carres }));
}

export function dureeCourte(s: number | null): string {
  if (s == null) return "non mesuré";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  // Arrondir d'abord : arrondir les seules minutes rendait « 4 h 60 » (2026-12-28).
  const min = Math.round(s / 60);
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}
