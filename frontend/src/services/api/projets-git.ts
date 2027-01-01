import { fetchJSON } from "./base";

// ── Projects & Git (P-002 legacy routes, mounted since HOS-066B under
// /api/v1/projects and /api/v1/git/* via mount_legacy_under_api, but never
// given a Cockpit surface) ──
//
// A "GitHub repo" here is just a local checkout whose git remote points at
// GitHub — there is no separate OAuth/API integration to build. git_tools.py
// shells real git (status/log/branches/diff) and, for create_pull_request,
// the real `gh` CLI, gated through Aegis (git_critical: mandatory
// validation). Linking a project is exactly "give Hermes a local folder
// path"; nothing about it is simulated.

export interface ProjectDTO {
  id: string;
  name: string;
  description: string;
  root_path: string | null;
  // Independent of root_path — both can be set together (HOS-08x
  // Workspace/Filesystem tool layer), mirroring Mission's existing
  // local_path/repository/branch binding rather than one-or-the-other.
  repository: string | null;
  branch: string | null;
  status: string;
  // Real, on-disk-tested state — never set from the frontend. "unvalidated"
  // until POST /projects/{id}/validate actually probes root_path.
  validation_status: "unvalidated" | "valid" | "invalid" | null;
  validated_accessible: boolean | null;
  validated_readable: boolean | null;
  validated_writable: boolean | null;
  validation_detail: string | null;
  validated_at: string | null;
  tags: string[];
  /** « code » (un dossier de travail) ou « documentaire » (sans dossier). */
  kind: "code" | "documentaire";
  /** Consignes injectées dans chaque conversation liée, bornées. */
  instructions: string;
  /** Où tourne le terminal de l'agent : `isole` (Docker, défaut) ou `local_aegis`
   *  (sur la machine, chaque commande validée par un humain via Aegis). */
  terminal_mode?: "isole" | "local_aegis";
  /** Ce que l'agent fait sans demander ici ; vide = le niveau général de la Garde. */
  autonomie?: "low" | "medium" | "high" | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentProjetDTO {
  id: string;
  nom: string;
  taille: number;
  /** Revérifié à chaque lecture : un document non « intact » n'est pas injecté. */
  etat: "intact" | "absent" | "lien_refuse" | "hors_dossier" | "altere";
  ajoute_le: string | null;
}

export interface RapportContexteProjetDTO {
  projet?: string;
  nom?: string;
  type?: string;
  budget_car?: number;
  injecte_car?: number;
  erreur?: string;
  instructions?: { car: number; injecte_car: number; etat: "complet" | "tronque" } | null;
  documents?: { nom: string; taille: number; etat: "complet" | "tronque" | "omis"; raison?: string; injecte_car?: number }[];
  envoye_ce_tour?: boolean;
  note?: string;
}

export const projectsClient = {
  list: () => fetchJSON<ProjectDTO[]>("/projects"),
  create: (data: {
    name: string; description?: string; root_path?: string;
    repository?: string; branch?: string; tags?: string[];
    kind?: "code" | "documentaire"; instructions?: string;
  }) =>
    fetchJSON<ProjectDTO>("/projects", { method: "POST", body: JSON.stringify(data) }),
  update: (id: string, data: {
    name?: string; description?: string; root_path?: string;
    repository?: string; branch?: string; status?: string; tags?: string[];
    kind?: "code" | "documentaire"; instructions?: string;
  }) =>
    fetchJSON<ProjectDTO>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
  documents: (id: string) =>
    fetchJSON<{ documents: DocumentProjetDTO[] }>(`/projects/${id}/documents`),
  ajouterDocument: (id: string, nom: string, contenu: string) =>
    fetchJSON<{ document: DocumentProjetDTO }>(`/projects/${id}/documents`, {
      method: "POST", body: JSON.stringify({ nom, contenu }) }),
  supprimerDocument: (id: string, documentId: string) =>
    fetchJSON<{ deleted: boolean }>(`/projects/${id}/documents/${documentId}`, { method: "DELETE" }),
  /** Ce qu'une conversation liée recevra : le même calcul que l'injection. */
  contexte: (id: string) =>
    fetchJSON<{ texte: string; rapport: RapportContexteProjetDTO }>(`/projects/${id}/contexte`),
  validate: (id: string) =>
    fetchJSON<ProjectDTO>(`/projects/${id}/validate`, { method: "POST" }),
  /** `local_aegis` lève l'isolation du terminal : le nom exact du projet est exigé. */
  setTerminalMode: (id: string, mode: "isole" | "local_aegis", confirmation = "") =>
    fetchJSON<ProjectDTO>(`/projects/${id}/terminal-mode`, {
      method: "POST", body: JSON.stringify({ mode, confirmation }) }),
  setAutonomie: (id: string, niveau: string | null) =>
    fetchJSON<ProjectDTO>(`/projects/${id}/autonomie`, { method: "PUT", body: JSON.stringify({ niveau }) }),
  remove: (id: string) =>
    fetchJSON<{ deleted: boolean; id: string }>(`/projects/${id}`, { method: "DELETE" }),
};
