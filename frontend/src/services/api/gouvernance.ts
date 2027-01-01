import type { ApprobationAegis, EntreeJournal } from "@/types/hermes";
import { fetchJSON } from "./base";

// ── Governance ───────────────────────────────────────
export const governanceClient = {
  // G-38 : `rules` et `evaluate` visaient `/policy/*`, servi par
  // `backend/policy/` — retire. Ses dix regles n'etaient evaluees nulle
  // part et deux d'entre elles contredisaient la politique en vigueur ;
  // celle qui s'applique est servie par `securityClient.autonomy()`.
  // G-36 : `approvals`/`approve`/`reject` pointaient sur `/approval`, la
  // file de `backend/policy/` — un dictionnaire en memoire SANS PRODUCTEUR
  // (`set_policy_engine` n'est jamais appele, mesure du 2026-09-11). Le
  // cockpit affichait donc « file d'approbation vide » pendant qu'Aegis
  // accumulait des demandes reelles que personne ne pouvait decider.
  // Elles pointent desormais sur la file d'Aegis, qui est SQLite, qui
  // survit au redemarrage, et qui garde les actions.
  approvals: () => fetchJSON<ApprobationAegis[]>("/security/approvals"),
  /** `racineDeProjet` : l'accord couvre le projet 30 min, pas cette seule action. */
  /** `toujours` : en plus de cette action, une règle (ou un dossier ouvert en écriture) pour les prochaines. */
  approve: (id: string, racineDeProjet?: string, toujours = false) =>
    fetchJSON<ApprobationAegis>(`/security/approvals/${id}`, {
      method: "POST",
      body: JSON.stringify(toujours ? { approved: true, toujours: "projet" } : racineDeProjet
        ? { approved: true, portee: "arborescence", portee_racine: racineDeProjet, minutes: 30 }
        : { approved: true }),
    }),
  reject: (id: string) =>
    fetchJSON<ApprobationAegis>(`/security/approvals/${id}`, {
      method: "POST",
      body: JSON.stringify({ approved: false }),
    }),
  // G-37 : `audit` lisait `/audit`, servi par `backend/policy/audit_log.py`
  // — un anneau EN MEMOIRE ecrit par `PolicyEngine.evaluate`, qui n'est
  // jamais appele. Il rendait donc une liste vide par construction, a
  // chaque demarrage, pendant que le journal du §18
  // (`backend/core/audit_log.py`, SQLite + fichiers, redaction a
  // l'ecriture) portait six entrees reelles sans aucun lecteur.
  //
  // Meme defaut qu'en G-36, un onglet plus loin : un consommateur branche
  // sur la mauvaise source, que ni le compteur d'orphelins ni le typage
  // ne voyaient, parce que les deux surfaces existaient.
  journal: (params?: Record<string, string>) => {
    const qs = params ? "?" + new URLSearchParams(params) : "";
    return fetchJSON<EntreeJournal[]>(`/logs${qs}`);
  },
};
