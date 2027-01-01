"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  AppWindow, BookmarkPlus, Clock, Compass, Eye, FileText, Globe, HelpCircle, History, Layers, ListTree, MessageCircleQuestion, MessageSquarePlus, Minimize2, Repeat, SearchCheck, ShieldCheck,
  Sparkles, Target, Trash2,
} from "lucide-react";
import {
  conversationClient,
  type AgentSkills,
  type ConversationContextResponseDTO,
  type ConversationSummaryDTO,
} from "@/services/client";

/**
 * Slash commands (HOS-075, extended v2) — a small, honest set.
 *
 * `/clean` and `/resume` wrap real, pre-existing capabilities the Assistant
 * never surfaced (a fresh session, and `GET /conversation/sessions` which
 * had zero UI callers before this). Until HOS-101 `/resume` could only ever
 * offer conversations from the *current* backend process — the server kept
 * them in a dict — so the picker was empty after every restart and dropped
 * the oldest once a hundred had accumulated. It now lists what is on disk,
 * titled by each conversation's first question, and can erase one.
 * `/context` wraps a second such
 * endpoint — `GET /conversation/{id}/context` — which returns the
 * conversation's actual linked state (mission, agents, runtime, security
 * level), not the token-count estimate the composer already shows.
 * `/help` is the only command with no backend behind it: it just lists
 * this same array, so the namespace stays discoverable without a user
 * having to type "/" and guess.
 *
 * `/compact` (HOS-138 bis) wraps Hermes Agent's own `/compress` — real
 * context compaction, run by the agent itself, not a Hermes OS summary
 * pass. It was listed as `implemented: false` until the agent↔Hermes OS
 * MCP bridge was fixed (the agent's config.yaml never declared it — see
 * `backend/ral/adapters/prerequis_harnais.py`) and the agent's
 * `available_commands_update` notification was wired through
 * (`backend/ral/adapters/hermes_agent_acp.py`). Selecting it inserts the
 * real agent command text, same mechanism as a skill command below.
 */

export interface SlashCommand {
  cmd: string;
  label: string;
  description: string;
  icon: React.ElementType;
  implemented: boolean;
  /** Présent pour une compétence de l'agent (jamais pour une des 5
   *  commandes de conversation ci-dessous) : au lieu de déclencher une
   *  action locale (nouvelle session, panneau...), la sélectionner insère
   *  ce texte dans le composeur — l'opérateur complète et envoie comme un
   *  message normal, exactement le mécanisme que Hermes Agent lit déjà
   *  pour invoquer une compétence par son nom. */
  insertText?: string;
}

/** Convertit le nom d'une compétence en un jeton de commande tapable :
 *  minuscules, séparateurs réduits à des tirets. Les 81 compétences
 *  locales de l'agent ont des noms de fichier (`SKILL.md` sous un
 *  dossier), pas des noms de commande — sans cette normalisation,
 *  "Web Search" ne matcherait jamais l'entrée "/web-search". */
function slugifierCompetence(nom: string): string {
  return nom.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
}

/** Aplati `GET /skills/agent` (domaines → compétences) en commandes slash.
 *  Les 81 compétences réellement installées de Hermes Agent n'étaient
 *  jamais exposées ici — seules les 5 commandes de conversation
 *  l'étaient — alors qu'elles sont déjà lues par `backend/skills/registre.py`
 *  et affichées ailleurs (l'onglet Skills). */
export function skillsToSlashCommands(data: AgentSkills | undefined): SlashCommand[] {
  if (!data) return [];
  const commandes: SlashCommand[] = [];
  for (const domaine of data.domaines) {
    for (const c of domaine.competences) {
      const slug = slugifierCompetence(c.nom);
      if (!slug) continue;
      commandes.push({
        cmd: `/${slug}`,
        label: `/${slug}`,
        description: c.description || domaine.nom,
        icon: Sparkles,
        implemented: true,
        insertText: `/${slug} `,
      });
    }
  }
  return commandes;
}

/** Aplati `GET /conversation/{id}/commands` (HOS-138 bis) en commandes
 *  slash. `/compress` est exclue par défaut : `/compact` ci-dessous la
 *  couvre déjà avec un libellé plus clair, l'annoncer une seconde fois ne
 *  serait qu'une redite. Toute commande dont le nom entre déjà en
 *  collision avec une commande statique (`/help`, `/context`, ...) est
 *  aussi exclue — deux entrées `/help` de sens différent confondrait plus
 *  que ça n'aiderait. */
export function agentCommandsToSlashCommands(
  data: { name: string; description: string; hint?: string }[] | undefined,
  exclude: string[] = ["compress"],
): SlashCommand[] {
  if (!data) return [];
  const statiques = new Set(SLASH_COMMANDS.map((c) => c.cmd.slice(1)));
  const exclues = new Set(exclude);
  return data
    .filter((c) => c.name && !statiques.has(c.name) && !exclues.has(c.name))
    .map((c) => ({
      cmd: `/${c.name}`,
      label: `/${c.name}`,
      description: c.description || "Commande de l'agent",
      icon: Sparkles,
      implemented: true,
      insertText: `/${c.name} `,
    }));
}

export const SLASH_COMMANDS: SlashCommand[] = [
  { cmd: "/help", label: "/help", description: "Lister les commandes disponibles",
    icon: HelpCircle, implemented: true },
  { cmd: "/clean", label: "/clean", description: "Démarrer une nouvelle conversation",
    icon: MessageSquarePlus, implemented: true },
  { cmd: "/resume", label: "/resume", description: "Reprendre une conversation — y compris d'avant un redémarrage",
    icon: History, implemented: true },
  { cmd: "/context", label: "/context", description: "État réel de la conversation — mission, agents, runtime, sécurité",
    icon: Compass, implemented: true },
  { cmd: "/compact", label: "/compact", description: "Compacter le contexte de la conversation (par l'agent)",
    icon: Minimize2, implemented: true, insertText: "/compress " },
  { cmd: "/recherche", label: "/recherche", description: "Recherche approfondie : un plan à valider, puis un rapport sourcé",
    icon: Globe, implemented: true, insertText: "/recherche " },
  { cmd: "/web", label: "/web", description: "Chercher sur plusieurs sites, comparer, citer chaque source",
    icon: Globe, implemented: true, insertText: "/web " },
  { cmd: "/fond", label: "/fond", description: "Faire ce travail à côté et te prévenir à la fin", icon: Layers, implemented: true, insertText: "/fond " },
  { cmd: "/btw", label: "/btw", description: "Ouvrir le chat parallèle : une question en passant, sans interrompre", icon: MessageCircleQuestion, implemented: true, insertText: "/btw " },
  { cmd: "/objectif", label: "/objectif", description: "Continuer tour après tour jusqu'au résultat, puis vérifier", icon: Target, implemented: true, insertText: "/objectif " },
  { cmd: "/relire", label: "/relire", description: "Faire vérifier la dernière réponse par un regard neuf", icon: SearchCheck, implemented: true, insertText: "/relire" },
  { cmd: "/surveille", label: "/surveille", description: "Te prévenir : carte, fichier, page web ou travail de l'Atelier", icon: Eye, implemented: true, insertText: "/surveille " },
  { cmd: "/repete", label: "/repete", description: "Reposer une demande : /repete 30 min … ou /repete 08:00 …", icon: Repeat, implemented: true, insertText: "/repete " },
  { cmd: "/document", label: "/document", description: "Ouvrir le document que tu tiens avec Hermes", icon: FileText, implemented: true, insertText: "/document" },
  { cmd: "/encours", label: "/encours", description: "Tout ce qui tourne : répondre, arrêter, ouvrir", icon: ListTree, implemented: true, insertText: "/encours" },
  { cmd: "/pages", label: "/pages", description: "Rouvrir une mini-page que le chat a faite", icon: AppWindow, implemented: true, insertText: "/pages" },
  { cmd: "/securite", label: "/securite", description: "Contrôler la sécurité du projet lié, sans rien modifier", icon: ShieldCheck, implemented: true, insertText: "/securite" },
  { cmd: "/corrige", label: "/corrige", description: "Retenir une correction pour les prochaines conversations", icon: BookmarkPlus, implemented: true, insertText: "/corrige " },
];

export function matchSlashCommands(input: string, extra: SlashCommand[] = []): SlashCommand[] {
  if (!input.startsWith("/") || input.includes(" ")) return [];
  const q = input.slice(1).toLowerCase();
  return [...SLASH_COMMANDS, ...extra].filter((c) => c.cmd.slice(1).startsWith(q));
}

export function SlashCommandMenu({
  matches, activeIndex, onPick,
}: {
  matches: SlashCommand[];
  activeIndex: number;
  onPick: (cmd: SlashCommand) => void;
}) {
  const activeRef = useRef<HTMLButtonElement>(null);
  // Le menu est maintenant borne en hauteur et defile (plus de 80
  // competences a plat le debordaient) : sans ce recentrage, les fleches
  // deplacent la selection hors de la zone visible sans que rien ne suive.
  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  if (matches.length === 0) return null;
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 6 }}
      transition={{ duration: 0.13 }}
      className="absolute bottom-full left-0 z-20 mb-2 max-h-80 w-80 overflow-y-auto rounded-xl
        border border-hermes-border bg-hermes-card p-1.5 shadow-2xl"
    >
      {matches.map((c, i) => (
        <button
          key={c.cmd}
          ref={i === activeIndex ? activeRef : undefined}
          onClick={() => onPick(c)}
          className={`flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors
            ${i === activeIndex ? "bg-hermes-cyan/[0.09]" : "hover:bg-hermes-elevated/60"}`}
        >
          <c.icon size={13} className={`mt-0.5 shrink-0 ${c.implemented ? "text-hermes-cyan" : "text-hermes-amber"}`} />
          <span className="min-w-0 flex-1">
            <span className="font-mono text-petit text-hermes-text-bright">{c.label}</span>
            <span className="line-clamp-1 block text-mini text-hermes-muted">{c.description}</span>
          </span>
        </button>
      ))}
    </motion.div>
  );
}

export function SessionPicker({
  currentSessionId, onPick, onClose, onDeleted,
}: {
  currentSessionId: string;
  onPick: (sessionId: string) => void;
  onClose: () => void;
  /** Called when the *active* conversation is the one erased — the caller
   *  is then pointing at a session that no longer exists and has to open a
   *  fresh one. */
  onDeleted?: (sessionId: string) => void;
}) {
  const [sessions, setSessions] = useState<ConversationSummaryDTO[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await conversationClient.sessions();
        if (!cancelled) setSessions(data.sessions);
      } catch {
        if (!cancelled) setError("Impossible de charger les sessions.");
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Two clicks, not a browser confirm(): erasing a transcript is
  // irreversible, and a native dialog in a full-screen cockpit reads as a
  // crash. The row itself becomes the confirmation.
  const remove = async (id: string) => {
    if (confirmingId !== id) { setConfirmingId(id); return; }
    setConfirmingId(null);
    setSessions((prev) => (prev ?? []).filter((s) => s.session_id !== id));
    try {
      await conversationClient.remove(id);
      if (id === currentSessionId) onDeleted?.(id);
    } catch {
      setError("Suppression impossible — la conversation est toujours là.");
      try {
        const data = await conversationClient.sessions();
        setSessions(data.sessions);
      } catch { /* the error above already says what happened */ }
    }
  };

  const sorted = useMemo(
    () => [...(sessions ?? [])].sort((a, b) => b.updated_at.localeCompare(a.updated_at)),
    [sessions],
  );

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm"
      onClick={onClose}>
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: 0.16 }}
        onClick={(e) => e.stopPropagation()}
        className="max-h-[70vh] w-[420px] overflow-hidden rounded-2xl border border-hermes-border bg-hermes-card shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-hermes-border/60 px-4 py-3">
          <History size={13} className="text-hermes-cyan" />
          <h3 className="font-mono text-petit libelle text-hermes-muted">
            Reprendre une session
          </h3>
        </div>
        <div className="max-h-[55vh] overflow-y-auto p-1.5">
          {error && <p className="px-3 py-3 text-petit text-hermes-red">{error}</p>}
          {!error && sessions === null && (
            <p className="px-3 py-3 text-petit text-hermes-dim">Chargement…</p>
          )}
          {!error && sessions !== null && sorted.length === 0 && (
            <p className="px-3 py-3 text-petit text-hermes-dim">Aucune session enregistrée.</p>
          )}
          {sorted.map((s) => (
            <div
              key={s.session_id}
              className={`group flex items-center gap-1 rounded-lg pr-1.5 transition-colors
                ${s.session_id === currentSessionId ? "bg-hermes-cyan/[0.09]" : "hover:bg-hermes-elevated/60"}`}
            >
              <button
                onClick={() => onPick(s.session_id)}
                className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2.5 text-left"
              >
                <span className="min-w-0 flex-1">
                  {/* The title is what a person recognises; the id is what
                      they quote in a bug report. Both, in that order. */}
                  <span className={`block truncate text-petit ${s.title
                    ? "text-hermes-text-bright" : "italic text-hermes-dim"}`}>
                    {s.title || "Conversation sans message"}
                  </span>
                  <span className="mt-0.5 flex items-center gap-2 font-mono text-mini text-hermes-muted">
                    <Clock size={9} />{new Date(s.updated_at).toLocaleString("fr-FR")}
                    <span>· {s.message_count} message(s)</span>
                  </span>
                </span>
                {s.session_id === currentSessionId && (
                  <span className="shrink-0 rounded border border-hermes-cyan/40 bg-hermes-cyan/10
                    px-1.5 py-0.5 font-mono text-mini libelle text-hermes-cyan">active</span>
                )}
              </button>
              <button
                onClick={() => void remove(s.session_id)}
                onBlur={() => setConfirmingId((id) => (id === s.session_id ? null : id))}
                aria-label={confirmingId === s.session_id
                  ? "Confirmer la suppression" : "Supprimer la conversation"}
                title={confirmingId === s.session_id
                  ? "Cliquer à nouveau pour supprimer définitivement"
                  : "Supprimer la conversation"}
                className={`shrink-0 rounded-md p-1.5 transition-all
                  ${confirmingId === s.session_id
                    ? "bg-hermes-red/15 text-hermes-red opacity-100"
                    : "text-hermes-dim opacity-0 hover:text-hermes-red focus:opacity-100 group-hover:opacity-100"}`}
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}
        </div>
      </motion.div>
    </div>
  );
}

/** "/help" — SLASH_COMMANDS plus, when loaded, the agent's own installed
 *  skills (`extra`) — a static readout, the backend call already happened
 *  wherever `extra` was built. */
export function HelpPanel({ onClose, extra = [] }: { onClose: () => void; extra?: SlashCommand[] }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm"
      onClick={onClose}>
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: 0.16 }}
        onClick={(e) => e.stopPropagation()}
        className="max-h-[70vh] w-[420px] overflow-hidden rounded-2xl border border-hermes-border bg-hermes-card shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-hermes-border/60 px-4 py-3">
          <HelpCircle size={13} className="text-hermes-cyan" />
          <h3 className="font-mono text-petit libelle text-hermes-muted">
            Commandes disponibles
          </h3>
        </div>
        <div className="max-h-[55vh] overflow-y-auto p-1.5">
          {[...SLASH_COMMANDS, ...extra].map((c) => (
            <div key={c.cmd} className="flex items-start gap-2.5 rounded-lg px-3 py-2.5">
              <c.icon size={13} className={`mt-0.5 shrink-0 ${c.implemented ? "text-hermes-cyan" : "text-hermes-amber"}`} />
              <span className="min-w-0 flex-1">
                <span className="font-mono text-petit text-hermes-text-bright">{c.label}</span>
                <span className="mt-0.5 block text-mini leading-relaxed text-hermes-muted">{c.description}</span>
              </span>
            </div>
          ))}
        </div>
      </motion.div>
    </div>
  );
}

const CONTEXT_FIELDS: { key: keyof NonNullable<ConversationContextResponseDTO["context"]>; label: string }[] = [
  { key: "active_mission_id", label: "Mission active" },
  { key: "active_goal_id", label: "Objectif actif" },
  { key: "active_agents", label: "Agents actifs" },
  { key: "current_runtime", label: "Runtime" },
  { key: "current_model", label: "Modèle" },
  { key: "workspace_status", label: "Espace de travail" },
  { key: "security_level", label: "Niveau de sécurité" },
];

function formatContextValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.length ? v.join(", ") : "—";
  return String(v);
}

/** Le passé que le modèle voit (2026-09-28) : combien de messages lui
 *  arrivent mot pour mot, résumés ou plus du tout — et le résumé lui-même,
 *  pour que l'opérateur lise ce que le modèle croit savoir. */
function ResumeSection({ etat }: { etat: NonNullable<ConversationContextResponseDTO["resume"]> }) {
  const lignes: [string, string][] = [
    ["Messages transmis mot pour mot", String(etat.gardes)],
    ["Anciens messages résumés", etat.anciens ? String(etat.resumes) : "—"],
  ];
  if (etat.en_attente) lignes.push(["En attente du prochain résumé", `${etat.en_attente} (transmis tels quels)`]);
  if (etat.tronques) lignes.push(["Coupés, non transmis", String(etat.tronques)]);
  if (etat.en_cours) lignes.push(["Résumé", "en cours (CPU, arrière-plan)"]);
  return (
    <div className="mt-4 border-t border-hermes-border/60 pt-3">
      <h4 className="mb-2 font-mono text-mini libelle text-hermes-muted">
        Mémoire de la conversation
      </h4>
      <dl className="space-y-2 font-mono text-petit">
        {lignes.map(([label, valeur]) => (
          <div key={label} className="flex items-baseline justify-between gap-3">
            <dt className="text-hermes-dim">{label}</dt>
            <dd className={`text-right ${label.startsWith("Coupés") ? "text-hermes-amber" : "text-hermes-text-bright"}`}>
              {valeur}
            </dd>
          </div>
        ))}
      </dl>
      {etat.texte ? (
        <p className="mt-3 whitespace-pre-wrap rounded-lg border border-hermes-border/60 bg-hermes-bg-deep/60 p-3
          text-petit leading-relaxed text-hermes-text">
          {etat.texte}
        </p>
      ) : etat.anciens === 0 ? (
        <p className="mt-2 text-petit text-hermes-dim">
          Toute la conversation tient dans la fenêtre : rien à résumer.
        </p>
      ) : null}
    </div>
  );
}

/** "/context" — the real GET /conversation/{id}/context payload: what the
 *  conversation is actually linked to server-side, not a token count. */
export function ContextPanel({
  sessionId, onClose,
}: {
  sessionId: string;
  onClose: () => void;
}) {
  const [data, setData] = useState<ConversationContextResponseDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await conversationClient.context(sessionId);
        if (!cancelled) setData(res);
      } catch {
        if (!cancelled) setError("Impossible de charger l'état de la conversation.");
      }
    })();
    return () => { cancelled = true; };
  }, [sessionId]);

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm"
      onClick={onClose}>
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: 0.16 }}
        onClick={(e) => e.stopPropagation()}
        className="max-h-[70vh] w-[420px] overflow-hidden rounded-2xl border border-hermes-border bg-hermes-card shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-hermes-border/60 px-4 py-3">
          <Compass size={13} className="text-hermes-cyan" />
          <h3 className="font-mono text-petit libelle text-hermes-muted">
            État de la conversation
          </h3>
        </div>
        <div className="max-h-[55vh] overflow-y-auto p-4">
          {error && <p className="text-petit text-hermes-red">{error}</p>}
          {!error && !data && <p className="text-petit text-hermes-dim">Chargement…</p>}
          {!error && data && !data.success && (
            <p className="text-petit text-hermes-red">{data.error || "Session introuvable."}</p>
          )}
          {!error && data?.success && data.context && (
            <dl className="space-y-2.5 font-mono text-petit">
              {CONTEXT_FIELDS.map(({ key, label }) => (
                <div key={key} className="flex items-baseline justify-between gap-3">
                  <dt className="text-hermes-dim">{label}</dt>
                  <dd className="truncate text-right text-hermes-text-bright">
                    {formatContextValue(data.context![key])}
                  </dd>
                </div>
              ))}
            </dl>
          )}
          {!error && data?.success && data.resume && <ResumeSection etat={data.resume} />}
        </div>
      </motion.div>
    </div>
  );
}
