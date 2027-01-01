import { fetchJSON } from "./base";

// ── Filesystem browse (read-only, directories only — Phase 10's "add a
// workspace" folder picker). Not Aegis-gated: there is nothing yet to
// check against before a folder is registered as a Project. Selecting a
// result here only pre-fills the create-project form. ──

export interface FilesystemBrowseDTO {
  path: string | null;
  parent: string | null;
  directories: string[];
}

export const filesystemBrowseClient = {
  browse: (path?: string) =>
    fetchJSON<FilesystemBrowseDTO>(
      `/filesystem/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`,
    ),
  /** Ouvre un vrai dialogue Windows (le backend tourne sur la même machine
   *  que le navigateur qui affiche le Cockpit) plutôt que la liste de
   *  sous-dossiers ci-dessus. `path: null` = l'opérateur a annulé, pas une
   *  erreur. Peut rester en attente plusieurs minutes tant que le
   *  dialogue est ouvert. */
  pickFolder: (startDir?: string) =>
    fetchJSON<{ path: string | null; cancelled: boolean }>("/filesystem/pick-folder", {
      method: "POST",
      body: JSON.stringify(startDir ? { start_dir: startDir } : {}),
    }),
};

export interface GitCommitDTO {
  sha: string;
  author: string;
  date: string;
  subject: string;
}

export interface GitStatusDTO {
  branch: string;
  detached: boolean;
  dirty: boolean;
  staged: string[];
  modified: string[];
  untracked: string[];
  ahead: number;
  behind: number;
  protected: boolean;
}

export interface GitWriteResultDTO {
  applied: boolean;
  operation: string;
  verdict: string;
  reason: string;
  output: string;
  detail: Record<string, unknown>;
}

export const gitClient = {
  // `project_id` n'est pas decoratif : depuis HOS-292 l'habilitation de
  // workspace est **nominative**, donc un appel qui ne nomme pas le projet
  // ne recoit que la liste blanche statique et repond 403 sur un dossier
  // utilisateur. Mesure au navigateur le 2026-09-11 : le panneau Projet
  // affichait « statut git indisponible » sur un workspace pourtant valide,
  // parce que cette ligne omettait le parametre.
  status: (repoPath: string, projectId?: string) =>
    fetchJSON<GitStatusDTO>(
      `/git/status?repo_path=${encodeURIComponent(repoPath)}` +
      (projectId ? `&project_id=${encodeURIComponent(projectId)}` : "")),
  log: (repoPath: string, projectId?: string, limit = 5) =>
    fetchJSON<GitCommitDTO[]>(
      `/git/log?repo_path=${encodeURIComponent(repoPath)}&limit=${limit}` +
      (projectId ? `&project_id=${encodeURIComponent(projectId)}` : "")),
  branches: (repoPath: string, projectId?: string) =>
    fetchJSON<{ current: string; local: string[]; remote: string[] }>(
      `/git/branches?repo_path=${encodeURIComponent(repoPath)}` +
      (projectId ? `&project_id=${encodeURIComponent(projectId)}` : "")),
  diff: (repoPath: string, projectId?: string) =>
    fetchJSON<{ diff: string; staged: boolean }>(
      `/git/diff?repo_path=${encodeURIComponent(repoPath)}` +
      (projectId ? `&project_id=${encodeURIComponent(projectId)}` : "")),
  /** Annule un commit par un commit inverse (jamais une réécriture de
   *  l'historique) — sous Aegis, comme toute écriture git. */
  revert: (data: { repo_path: string; sha: string; project_id?: string }) =>
    fetchJSON<GitWriteResultDTO>("/git/revert", { method: "POST", body: JSON.stringify(data) }),
  createPullRequest: (data: {
    repo_path: string; title: string; body: string; base?: string; project_id?: string;
  }) =>
    fetchJSON<GitWriteResultDTO>("/git/pull-request", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  commit: (data: {
    repo_path: string; message: string; paths?: string[]; project_id?: string;
  }) =>
    fetchJSON<GitWriteResultDTO>("/git/commit", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  push: (data: {
    repo_path: string; remote?: string; branch?: string;
    set_upstream?: boolean; project_id?: string;
  }) =>
    fetchJSON<GitWriteResultDTO>("/git/push", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
