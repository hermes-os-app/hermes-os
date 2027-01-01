"use client";

import React, { useCallback, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  CheckCircle2, ChevronDown, ChevronLeft, CircleDot, FileDiff, FolderGit2, FolderOpen,
  GitBranch, GitCommit, GitPullRequest, History, Plus, ShieldAlert, Trash2, Unlink, XCircle,
} from "lucide-react";
import {
  useCreateProject, useCreatePullRequest, useFilesystemBrowse,
  useGitBranches, useGitCommit, useGitDiff, useGitLog, useGitPush, useGitRevert, useGitStatus,
  usePickFolder, useProjects, useRemoveProject, useUpdateProject, useValidateProject,
} from "@/hooks/use-api";
import { useProjetLie } from "@/hooks/use-projet-lie";
import type { GitStatusDTO, ProjectDTO } from "@/services/client";
import { EspaceProjet } from "./espace-projet";
import { RailPanel, Placeholder } from "./rail-primitives";
import { statutDe } from "@/services/erreur-api";

/**
 * Local folder / GitHub repo access — Workspace/Filesystem tool layer.
 *
 * A Project *is* the authorized-workspace concept the filesystem tools are
 * scoped to (backend/projects/project_manager.py's module docstring) —
 * root_path only ever grants an agent/the chat real filesystem access once
 * POST /projects/{id}/validate has really probed it on disk and Aegis's
 * dynamic whitelist picks it up (security/aegis_engine.py).
 *
 * Refonte du 2026-09-27, trois défauts relevés en le regardant tourner :
 * - aucun moyen de **choisir un workspace déjà enregistré** : le panneau
 *   n'offrait que le formulaire de création, si bien que chaque retour
 *   recréait une fiche (et la liste s'allongeait d'essais) ;
 * - des restes Windows sous Omarchy : le navigateur de dossiers joignait
 *   les chemins avec `\` (il ne descendait donc dans aucun dossier), et
 *   « Parcourir » répondait 501 — le dialogue passe désormais par le
 *   portail XDG ;
 * - un commit « git add -A » à l'aveugle : on voit maintenant les fichiers
 *   modifiés, on choisit ceux à committer, on lit le diff, l'historique
 *   récent, et la PR vise une branche existante plutôt que `main` en dur.
 */

const DERNIER_PROJET = "hermes.assistant.project";

const champ = "w-full rounded-md border border-hermes-border bg-hermes-bg-deep px-2.5 py-1.5 font-mono text-petit text-hermes-text placeholder-hermes-dim focus:outline-none focus:border-hermes-sodium";
const bouton = "rounded-md border py-1.5 text-petit font-medium transition-colors disabled:pointer-events-none disabled:opacity-40";

/** Joint un chemin avec le séparateur du chemin lui-même — le backend
 *  peut tourner sous Linux (Omarchy) ou Windows. */
function joindre(dossier: string, nom: string): string {
  const sep = dossier.includes("\\") && !dossier.includes("/") ? "\\" : "/";
  return dossier.endsWith(sep) ? `${dossier}${nom}` : `${dossier}${sep}${nom}`;
}

function DirectoryBrowser({ onPick, onClose }: { onPick: (path: string) => void; onClose: () => void }) {
  const [browsePath, setBrowsePath] = useState<string | undefined>(undefined);
  const browse = useFilesystemBrowse(browsePath, true);

  return (
    <motion.div
      initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }}
      transition={{ duration: 0.14 }}
      className="absolute left-0 right-0 top-full z-30 mt-1 max-h-72 overflow-hidden rounded-lg border border-hermes-border-bright bg-hermes-elevated shadow-panel"
    >
      <div className="flex items-center gap-1.5 border-b border-hermes-border px-2 py-1.5">
        {browse.data?.parent && (
          <button onClick={() => setBrowsePath(browse.data!.parent!)} title="Dossier parent" className="shrink-0 text-hermes-muted hover:text-hermes-sodium">
            <ChevronLeft size={14} />
          </button>
        )}
        <span className="min-w-0 flex-1 truncate font-mono text-petit text-hermes-muted">{browse.data?.path ?? "Emplacements de départ"}</span>
        <button onClick={onClose} className="shrink-0 text-petit text-hermes-muted hover:text-hermes-alarm">Fermer</button>
      </div>
      {browse.data?.path && (
        <button
          onClick={() => onPick(browse.data!.path!)}
          className="flex w-full items-center gap-1.5 border-b border-hermes-border px-2 py-1.5 text-left text-petit text-hermes-sodium hover:bg-hermes-sodium/10"
        >
          <CheckCircle2 size={12} /> Choisir ce dossier
        </button>
      )}
      <div className="max-h-48 overflow-y-auto">
        {browse.isLoading && <Placeholder>Lecture du dossier…</Placeholder>}
        {browse.isError && <Placeholder>Impossible de lire ce dossier.</Placeholder>}
        {browse.data?.directories.map((name) => {
          const full = browse.data!.path ? joindre(browse.data!.path, name) : name;
          return (
            <button key={full} onClick={() => setBrowsePath(full)} className="flex w-full items-center gap-1.5 px-2 py-1.5 text-left font-mono text-petit text-hermes-text hover:bg-hermes-card">
              <FolderOpen size={12} className="shrink-0 text-hermes-muted" /> {name}
            </button>
          );
        })}
        {browse.data && browse.data.directories.length === 0 && <Placeholder>Aucun sous-dossier.</Placeholder>}
      </div>
    </motion.div>
  );
}

function LinkForm({ onLinked }: { onLinked: (id: string) => void }) {
  const [name, setName] = useState("");
  const [rootPath, setRootPath] = useState("");
  const [repository, setRepository] = useState("");
  const [branch, setBranch] = useState("");
  const [browserOpen, setBrowserOpen] = useState(false);
  /** Un projet documentaire n'a pas de dossier : consignes et documents. */
  const [documentaire, setDocumentaire] = useState(false);
  const create = useCreateProject();
  const pickFolder = usePickFolder();

  // Le dialogue du système d'abord ; la liste de sous-dossiers n'est qu'un
  // repli, pour un Cockpit ouvert depuis une autre machine (501).
  const browse = useCallback(() => {
    pickFolder.mutate(rootPath.trim() || undefined, {
      onSuccess: (r) => { if (r.path) setRootPath(r.path); },
      onError: () => setBrowserOpen(true),
    });
  }, [rootPath, pickFolder]);

  const submit = useCallback((e: React.FormEvent) => {
    e.preventDefault();
    if (documentaire) {
      if (!name.trim()) return;
      create.mutate({ name: name.trim(), kind: "documentaire" }, { onSuccess: (project) => onLinked(project.id) });
      return;
    }
    if (!rootPath.trim() && !repository.trim()) return;
    create.mutate(
      {
        name: name.trim() || rootPath.trim().split(/[\\/]/).filter(Boolean).pop() || repository.trim(),
        root_path: rootPath.trim() || undefined,
        repository: repository.trim() || undefined,
        branch: branch.trim() || undefined,
      },
      { onSuccess: (project) => onLinked(project.id) },
    );
  }, [name, rootPath, repository, branch, create, onLinked, documentaire]);

  if (documentaire) {
    return (
      <form onSubmit={submit} className="space-y-2">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Nom du projet" className={champ} autoFocus />
        <p className="text-petit text-hermes-muted">Sans dossier : des consignes et des documents, aucun accès fichier pour l&apos;agent.</p>
        <button type="submit" disabled={!name.trim() || create.isPending}
          className={`${bouton} w-full border-hermes-sodium/60 bg-hermes-sodium/15 text-hermes-sodium hover:bg-hermes-sodium/25`}>
          {create.isPending ? "Enregistrement…" : "Créer et lier"}
        </button>
        <button type="button" onClick={() => setDocumentaire(false)} className="text-petit text-hermes-muted hover:text-hermes-sodium">
          ← Un projet avec un dossier de travail
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <button type="button" onClick={() => setDocumentaire(true)} className="text-petit text-hermes-muted hover:text-hermes-sodium">
        Projet documentaire (sans dossier) →
      </button>
      <div className="relative">
        <div className="flex gap-1.5">
          <input value={rootPath} onChange={(e) => setRootPath(e.target.value)} placeholder="Chemin complet du dossier" className={`${champ} min-w-0 flex-1`} />
          <button
            type="button" onClick={browse} disabled={pickFolder.isPending}
            title={pickFolder.isPending ? "Dialogue ouvert sur le bureau…" : "Parcourir…"}
            className="shrink-0 rounded-md border border-hermes-border px-2 text-hermes-muted hover:border-hermes-sodium hover:text-hermes-sodium disabled:opacity-40"
          >
            <FolderOpen size={14} />
          </button>
        </div>
        {pickFolder.isPending && <p className="mt-1 text-petit text-hermes-muted">Le sélecteur de dossier est ouvert sur ton bureau…</p>}
        <AnimatePresence>
          {browserOpen && <DirectoryBrowser onPick={(path) => { setRootPath(path); setBrowserOpen(false); }} onClose={() => setBrowserOpen(false)} />}
        </AnimatePresence>
      </div>
      <input value={repository} onChange={(e) => setRepository(e.target.value)} placeholder="Dépôt GitHub (optionnel), ex : owner/repo" className={champ} />
      <div className="flex gap-1.5">
        <input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="Branche" className={`${champ} min-w-0 flex-1`} />
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Nom" className={`${champ} min-w-0 flex-1`} />
      </div>
      <button
        type="submit" disabled={(!rootPath.trim() && !repository.trim()) || create.isPending}
        className={`${bouton} w-full border-hermes-sodium/60 bg-hermes-sodium/15 text-hermes-sodium hover:bg-hermes-sodium/25`}
      >
        {create.isPending ? "Enregistrement…" : "Enregistrer et lier"}
      </button>
      {create.isError && <p className="text-petit text-hermes-alarm">{create.error instanceof Error ? create.error.message : "Échec de l'enregistrement."}</p>}
    </form>
  );
}

/** Choisir le projet de cette conversation, ou en créer un. */
function Selecteur({ projets, onLinked }: { projets: ProjectDTO[]; onLinked: (id: string) => void }) {
  const [creer, setCreer] = useState(false);
  return (
    <div className="flex flex-col gap-2">
      <p className="text-petit text-hermes-muted">Lié à un projet, l&apos;agent lit et modifie ses fichiers.</p>
      <div className="flex gap-2">
        {projets.length > 0 && (
          <select aria-label="Lier un projet" value="" onChange={(e) => e.target.value && onLinked(e.target.value)} className="conv-filtre min-w-0 flex-1">
            <option value="">Lier un projet…</option>
            {projets.map((p) => <option key={p.id} value={p.id} title={p.root_path ?? p.repository ?? ""}>{p.name}</option>)}
          </select>
        )}
        <button type="button" onClick={() => setCreer((v) => !v)} aria-expanded={creer} className="conv-filtre"><Plus size={14} aria-hidden className="mr-1 inline" />Nouveau</button>
      </div>
      {creer && <LinkForm onLinked={onLinked} />}
    </div>
  );
}

function ValidationBlock({ project }: { project: ProjectDTO }) {
  const validate = useValidateProject();
  if (!project.root_path) return null;

  if (project.validation_status !== "valid" && project.validation_status !== "invalid") {
    return (
      <button
        onClick={() => validate.mutate(project.id)} disabled={validate.isPending}
        className={`${bouton} flex w-full items-center justify-center gap-1.5 border-hermes-gold/60 bg-hermes-gold/10 text-hermes-gold hover:bg-hermes-gold/20`}
      >
        <ShieldAlert size={12} /> {validate.isPending ? "Vérification…" : "Valider l'accès (requis pour l'agent)"}
      </button>
    );
  }
  const ok = project.validation_status === "valid";
  const puce = (v: boolean | null | undefined, l: string) => (
    <span className={v ? "text-hermes-arc" : "text-hermes-alarm"}>{v ? "✓" : "✗"} {l}</span>
  );
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-petit">
      <span className={`flex items-center gap-1 font-medium ${ok ? "text-hermes-arc" : "text-hermes-alarm"}`}>
        {ok ? <CheckCircle2 size={12} /> : <XCircle size={12} />} {ok ? "Accès validé" : "Accès refusé"}
      </span>
      {puce(project.validated_readable, "lecture")}
      {puce(project.validated_writable, "écriture")}
      <button onClick={() => validate.mutate(project.id)} disabled={validate.isPending} className="text-hermes-muted hover:text-hermes-sodium disabled:opacity-40">
        {validate.isPending ? "…" : "revalider"}
      </button>
      {project.validation_detail && !ok && <div className="w-full text-hermes-muted">{project.validation_detail}</div>}
    </div>
  );
}

type Fichier = { chemin: string; etat: "indexé" | "modifié" | "nouveau" };

function fichiersDe(status: GitStatusDTO): Fichier[] {
  const vus = new Set<string>();
  const out: Fichier[] = [];
  for (const [liste, etat] of [[status.staged, "indexé"], [status.modified, "modifié"], [status.untracked, "nouveau"]] as const) {
    for (const f of liste) if (!vus.has(f)) { vus.add(f); out.push({ chemin: f, etat }); }
  }
  return out;
}

const TEINTE_ETAT: Record<Fichier["etat"], string> = {
  "indexé": "var(--hermes-arc)", "modifié": "var(--hermes-gold)", "nouveau": "var(--hermes-glacier)",
};

function Changements({ project, status }: { project: ProjectDTO; status: GitStatusDTO }) {
  const repoPath = project.root_path!;
  const fichiers = useMemo(() => fichiersDe(status), [status]);
  const [exclus, setExclus] = useState<Set<string>>(new Set());
  const [voirDiff, setVoirDiff] = useState(false);
  const [message, setMessage] = useState("");
  const diff = useGitDiff(repoPath, project.id, voirDiff);
  const commit = useGitCommit(repoPath, project.id);
  const push = useGitPush(repoPath, project.id);
  const choisis = fichiers.filter((f) => !exclus.has(f.chemin)).map((f) => f.chemin);

  const committer = (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim() || choisis.length === 0) return;
    commit.mutate(
      {
        repo_path: repoPath, message: message.trim(), project_id: project.id,
        // Tout sélectionné : on laisse le backend faire `add -A` (il voit
        // aussi les suppressions) ; sinon, seulement les fichiers cochés.
        paths: choisis.length === fichiers.length ? undefined : choisis,
      },
      { onSuccess: (r) => { if (r.applied) { setMessage(""); setExclus(new Set()); } } },
    );
  };

  return (
    <div className="space-y-2 border-t border-hermes-border pt-2">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-petit font-medium text-hermes-text">
          <GitCommit size={12} /> {fichiers.length ? `${fichiers.length} fichier(s) modifié(s)` : "Rien à committer"}
        </span>
        {fichiers.length > 0 && (
          <button onClick={() => setVoirDiff((v) => !v)} className="flex items-center gap-1 text-petit text-hermes-muted hover:text-hermes-sodium">
            <FileDiff size={12} /> {voirDiff ? "masquer le diff" : "voir le diff"}
          </button>
        )}
      </div>

      {fichiers.length > 0 && (
        <div className="max-h-40 space-y-0.5 overflow-y-auto rounded-md border border-hermes-border bg-hermes-bg-deep p-1.5">
          {fichiers.map((f) => (
            <label key={f.chemin} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-hermes-card">
              <input
                type="checkbox" checked={!exclus.has(f.chemin)} className="accent-[var(--hermes-sodium)]"
                onChange={() => setExclus((s) => { const n = new Set(s); if (n.has(f.chemin)) n.delete(f.chemin); else n.add(f.chemin); return n; })}
              />
              <span className="min-w-0 flex-1 truncate font-mono text-petit text-hermes-text" title={f.chemin}>{f.chemin}</span>
              <span className="shrink-0 text-mini" style={{ color: TEINTE_ETAT[f.etat] }}>{f.etat}</span>
            </label>
          ))}
        </div>
      )}

      {voirDiff && (
        <pre className="max-h-64 overflow-auto rounded-md border border-hermes-border bg-hermes-bg-deep p-2 font-mono text-mini leading-relaxed">
          {diff.isLoading ? <span className="text-hermes-muted">Lecture du diff…</span>
            : diff.isError ? <span className="text-hermes-alarm">Diff illisible.</span>
            : !diff.data?.diff ? <span className="text-hermes-muted">Aucune modification suivie (fichiers nouveaux non encore indexés).</span>
            : diff.data.diff.split("\n").map((l, i) => (
              <div key={i} className={
                l.startsWith("+") && !l.startsWith("+++") ? "text-hermes-arc"
                  : l.startsWith("-") && !l.startsWith("---") ? "text-hermes-alarm"
                  : l.startsWith("@@") ? "text-hermes-glacier" : "text-hermes-muted"}>{l || " "}</div>
            ))}
        </pre>
      )}

      {status.protected ? (
        <p className="text-petit text-hermes-muted">
          Branche protégée : commit et push directs refusés. Crée une branche de travail pour enregistrer.
        </p>
      ) : fichiers.length > 0 && (
        <form onSubmit={committer} className="space-y-1.5">
          <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Message de commit" className={champ} />
          <button
            type="submit" disabled={!message.trim() || choisis.length === 0 || commit.isPending}
            className={`${bouton} w-full border-hermes-sodium/60 bg-hermes-sodium/15 text-hermes-sodium hover:bg-hermes-sodium/25`}
          >
            {commit.isPending ? "Commit…" : `Committer ${choisis.length === fichiers.length ? "tout" : `${choisis.length} fichier(s)`}`}
          </button>
        </form>
      )}
      {!status.protected && <button
        onClick={() => push.mutate({ repo_path: repoPath, project_id: project.id })} disabled={push.isPending || status.ahead === 0}
        title={status.ahead === 0 ? "Aucun commit local à pousser" : undefined}
        className={`${bouton} w-full border-hermes-steel/60 bg-hermes-steel/10 text-hermes-steel hover:bg-hermes-steel/20`}
      >
        {push.isPending ? "Push…" : status.ahead > 0 ? `Pousser ${status.ahead} commit(s)` : "Rien à pousser"}
      </button>}

      {/* Un refus (branche protégée, Aegis) est une réponse normale du
          backend (applied=false), montrée telle quelle. */}
      {[commit.data, push.data].filter(Boolean).map((r, i) => (
        <div key={i} className={`rounded-md border px-2 py-1.5 text-petit ${r!.applied ? "border-hermes-arc/50 text-hermes-arc" : "border-hermes-gold/50 text-hermes-gold"}`}>
          {r!.applied ? `${r!.operation} appliqué.` : `Refusé (${r!.verdict}) : ${r!.reason}`}
        </div>
      ))}
      {(commit.isError || push.isError) && (
        <p className="text-petit text-hermes-alarm">{((commit.error ?? push.error) as Error | null)?.message ?? "Échec de la requête."}</p>
      )}
    </div>
  );
}

function Historique({ project, protegee }: { project: ProjectDTO; protegee: boolean }) {
  const log = useGitLog(project.root_path, project.id);
  const revert = useGitRevert(project.root_path, project.id);
  const [arme, setArme] = useState<string | null>(null);
  if (!log.data?.length) return null;
  return (
    <div className="space-y-1 border-t border-hermes-border pt-2">
      <div className="flex items-center gap-1.5 text-petit font-medium text-hermes-text"><History size={12} /> Derniers commits</div>
      {log.data.map((c) => (
        <div key={c.sha} className="group flex items-baseline gap-2 text-petit">
          <span className="shrink-0 font-mono text-hermes-glacier">{c.sha.slice(0, 7)}</span>
          <span className="min-w-0 flex-1 truncate text-hermes-text" title={`${c.subject} — ${c.author}`}>{c.subject}</span>
          {/* Deux temps : un clic arme, le second crée le commit inverse. */}
          {!protegee && (
            <button
              onClick={() => (arme === c.sha ? (revert.mutate({ repo_path: project.root_path!, sha: c.sha, project_id: project.id }), setArme(null)) : setArme(c.sha))}
              onBlur={() => setArme(null)}
              disabled={revert.isPending}
              title="Annuler ce commit par un commit inverse (l'historique n'est pas réécrit)"
              className={`shrink-0 text-mini ${arme === c.sha ? "text-hermes-alarm" : "text-hermes-muted opacity-0 group-hover:opacity-100 hover:text-hermes-alarm"}`}
            >
              {arme === c.sha ? "confirmer l'annulation" : "annuler"}
            </button>
          )}
        </div>
      ))}
      {revert.data && (
        <div className={`rounded-md border px-2 py-1.5 text-petit ${revert.data.applied ? "border-hermes-arc/50 text-hermes-arc" : "border-hermes-gold/50 text-hermes-gold"}`}>
          {revert.data.applied ? "Commit annulé (commit inverse créé)." : `Refusé (${revert.data.verdict}) : ${revert.data.reason}`}
        </div>
      )}
      {revert.isError && <p className="text-petit text-hermes-alarm">{(revert.error as Error).message}</p>}
    </div>
  );
}

function PullRequestForm({ project, branch }: { project: ProjectDTO; branch: string }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const branches = useGitBranches(project.root_path, project.id);
  const cibles = (branches.data?.local ?? []).filter((b) => b !== branch);
  const defaut = cibles.find((b) => b === "main") ?? cibles.find((b) => b === "master") ?? cibles[0] ?? "main";
  const [base, setBase] = useState<string | null>(null);
  const pr = useCreatePullRequest();

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    pr.mutate({ repo_path: project.root_path!, title: title.trim(), body: body.trim(), base: base ?? defaut, project_id: project.id });
  };

  return (
    <div className="border-t border-hermes-border pt-2">
      <button onClick={() => setOpen((v) => !v)} className="flex w-full items-center gap-1.5 text-petit text-hermes-muted hover:text-hermes-sodium">
        <GitPullRequest size={12} /> Ouvrir une pull request <ChevronDown size={12} className={`ml-auto transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <form onSubmit={submit} className="space-y-1.5 pt-2">
          <div className="flex items-center gap-1.5 text-petit text-hermes-muted">
            <span className="font-mono text-hermes-text">{branch}</span> →
            <select value={base ?? defaut} onChange={(e) => setBase(e.target.value)} className="rounded-md border border-hermes-border bg-hermes-bg-deep px-1.5 py-0.5 font-mono text-petit text-hermes-text">
              {(cibles.length ? cibles : [defaut]).map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          </div>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Titre de la pull request" className={champ} />
          <textarea value={body} onChange={(e) => setBody(e.target.value)} placeholder="Description (optionnelle)" rows={2} className={`${champ} resize-none`} />
          <button type="submit" disabled={!title.trim() || pr.isPending} className={`${bouton} w-full border-hermes-steel/60 bg-hermes-steel/10 text-hermes-steel hover:bg-hermes-steel/20`}>
            {pr.isPending ? "Ouverture…" : "Ouvrir la pull request"}
          </button>
        </form>
      )}
      {pr.data && (
        <div className={`mt-2 rounded-md border px-2 py-1.5 text-petit ${pr.data.applied ? "border-hermes-arc/50 text-hermes-arc" : "border-hermes-gold/50 text-hermes-gold"}`}>
          {pr.data.applied ? "PR ouverte." : `Refusée (${pr.data.verdict}) : ${pr.data.reason}`}
          {pr.data.output && <div className="mt-1 font-mono text-hermes-muted">{pr.data.output}</div>}
        </div>
      )}
      {pr.isError && <p className="mt-2 text-petit text-hermes-alarm">{pr.error instanceof Error ? pr.error.message : "Échec de la requête."}</p>}
    </div>
  );
}

export function ProjectPanel({ sessionId, onOuvrirConversation }: {
  sessionId?: string; onOuvrirConversation?: (id: string) => void;
}) {
  const { data: projects } = useProjects();
  const { projet: project, lier } = useProjetLie(sessionId);
  const gitStatus = useGitStatus(project?.root_path, project?.id);

  const link = useCallback((id: string) => {
    // Le dernier projet choisi, que la page Mémoire montre ; la conversation, elle, garde le sien côté serveur.
    window.localStorage.setItem(DERNIER_PROJET, id);
    void lier(id);
  }, [lier]);
  const unlink = useCallback(() => void lier(null), [lier]);

  // Supprimer la fiche (le dossier n'est pas touché) — deux temps, une
  // suppression à un clic dans une colonne dense part par accident.
  const supprimer = useRemoveProject();
  // Corriger un chemin plutôt que refaire une fiche (garde l'historique).
  const corriger = useUpdateProject();
  const [chemin, setChemin] = useState<string | null>(null);
  const [aConfirmer, setAConfirmer] = useState(false);
  const oublier = useCallback(() => {
    if (!project) return;
    supprimer.mutate(project.id, { onSuccess: () => { unlink(); setAConfirmer(false); } });
  }, [project, supprimer, unlink]);

  return (
    <RailPanel title="Projet" icon={<FolderGit2 size={14} />}>
      {!project ? (
        projects ? <Selecteur projets={projects} onLinked={link} /> : <Placeholder>Lecture des projets…</Placeholder>
      ) : (
        <div className="space-y-2.5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="truncate text-corps font-medium text-hermes-text-bright">{project.name}</div>
              {chemin !== null ? (
                <input
                  autoFocus value={chemin} onChange={(e) => setChemin(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setChemin(null);
                    if (e.key === "Enter" && chemin.trim()) {
                      corriger.mutate({ id: project.id, data: { root_path: chemin.trim() } }, { onSuccess: () => setChemin(null) });
                    }
                  }}
                  onBlur={() => setChemin(null)} placeholder="Chemin du dossier" className={champ}
                />
              ) : project.root_path ? (
                <button onClick={() => setChemin(project.root_path ?? "")} title="Corriger le chemin"
                  className="block w-full truncate text-left font-mono text-petit text-hermes-muted hover:text-hermes-sodium">
                  {project.root_path}
                </button>
              ) : null}
              {project.repository && (
                <div className="truncate font-mono text-petit text-hermes-muted">{project.repository}{project.branch ? `@${project.branch}` : ""}</div>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2.5">
              <button onClick={unlink} title="Changer de dossier, la fiche est conservée" className="text-hermes-muted hover:text-hermes-sodium">
                <Unlink size={13} />
              </button>
              <button
                onClick={() => (aConfirmer ? oublier() : setAConfirmer(true))} onBlur={() => setAConfirmer(false)} disabled={supprimer.isPending}
                title={aConfirmer ? "Confirmer : la fiche sera supprimée" : "Supprimer la fiche (le dossier n'est pas touché)"}
                className={`disabled:opacity-40 ${aConfirmer ? "text-hermes-alarm" : "text-hermes-muted hover:text-hermes-alarm"}`}
              >
                <Trash2 size={13} />
              </button>
            </div>
          </div>
          {aConfirmer && <p className="text-petit text-hermes-alarm">Clique de nouveau pour supprimer la fiche. Le dossier n&apos;est pas touché.</p>}
          {supprimer.isError && <p className="text-petit text-hermes-alarm">La suppression a échoué — la fiche est toujours là.</p>}

          <ValidationBlock project={project} />

          <EspaceProjet project={project} onOuvrirConversation={onOuvrirConversation} />

          {gitStatus.isLoading && <Placeholder>Lecture du statut git…</Placeholder>}
          {/* 403 : le backend refuse de lire un dossier dont l'accès n'est
              pas validé. Le dire « pas un dépôt git » envoyait chercher un
              problème de dépôt sur un dépôt sain (relevé le 2026-09-30). */}
          {gitStatus.isError && project.root_path && (
            <Placeholder>
              {project.validation_status !== "valid" && statutDe(gitStatus.error) === 403
                ? "Statut git disponible une fois l'accès validé."
                : "Pas un dépôt git (ou chemin inaccessible) : dossier lié quand même."}
            </Placeholder>
          )}
          {gitStatus.data && (
            <>
              <div className="flex flex-wrap items-center gap-1.5 text-petit">
                <span className="flex items-center gap-1 rounded-md border border-hermes-border px-1.5 py-0.5 font-mono text-hermes-text">
                  <GitBranch size={11} /> {gitStatus.data.branch}
                </span>
                {gitStatus.data.ahead > 0 && <span className="text-hermes-sodium">↑{gitStatus.data.ahead}</span>}
                {gitStatus.data.behind > 0 && <span className="text-hermes-glacier">↓{gitStatus.data.behind}</span>}
                {gitStatus.data.dirty && <span className="flex items-center gap-1 text-hermes-gold"><CircleDot size={10} /> modifié</span>}
                {gitStatus.data.protected && <span className="rounded-md border border-hermes-alarm/60 px-1.5 py-0.5 text-hermes-alarm" title="Commit et push directs refusés sur cette branche">protégée</span>}
              </div>
              {project.root_path && (
                <>
                  {/* Sur une branche protégée, on voit toujours les
                      changements et le diff ; seules les écritures sont
                      retirées, avec la raison. */}
                  <Changements project={project} status={gitStatus.data} />
                  {!gitStatus.data.protected && <PullRequestForm project={project} branch={gitStatus.data.branch} />}
                </>
              )}
              <Historique project={project} protegee={gitStatus.data.protected} />
            </>
          )}
        </div>
      )}
    </RailPanel>
  );
}
