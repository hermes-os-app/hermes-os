import type { VerificationLivraison } from "@/services/conversation-stream";
import type { TourResume } from "../conversation-stream";
import { API_BASE, fetchJSON } from "./base";
import { refusDe } from "../erreur-api";

// ── Conversation (HOS-062) ────────────────────────────────
// conversation-center.tsx held a module-level `mockSessionId` built from
// Math.random(), a generateMockResponse() that keyword-matched the user's text
// to canned French replies with invented confidence scores, and fake 800–1400 ms
// delays to look like thinking. /api/v1/conversation performs real intent
// classification and real approval gating (R-002 P3).

export interface ConversationIntentDTO {
  type: string;
  confidence: number;
  domain: string;
}

export interface ConversationReplyDTO {
  success: boolean;
  session_id: string;
  message: { role: string; content: string; timestamp: string };
  intent: ConversationIntentDTO | null;
  requires_approval: boolean;
  approval_request: { action: string; risk: string; description: string } | null;
  suggested_actions?: { label: string; action: string }[];
  status: string;
}

export interface ConversationSessionDTO {
  success: boolean;
  session_id: string;
  messages: {
    role: string;
    content: string;
    timestamp: string;
    agent_id?: string;
    mission_id?: string;
  }[];
}

/** One row of GET /conversation/sessions. `title` is derived server-side
 *  from the conversation's first user message and stored, so listing never
 *  loads a transcript (HOS-101). It is empty for a session nobody has
 *  spoken in yet — the caller decides what to show instead. */
/** `genre` absent : un fichier. Sinon un objet de Hermes OS, cité par sa phrase et non par un chemin. */
export interface MentionDTO { nom: string; chemin: string; lieu: string; insertion: string; genre?: "film" | "travail" | "modele" }

export interface ConversationSummaryDTO {
  session_id: string;
  user_id: string;
  status: string;
  /** Le titre choisi s'il existe, sinon le titre dérivé. */
  title: string;
  title_auto?: string;
  title_custom?: string | null;
  pinned?: boolean;
  archived?: boolean;
  project_id?: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
  /** Lu sur le registre des tours, pas sur `status`. */
  generating?: boolean;
  tour_actif?: string | null;
  /** Une action de ce tour attend l'accord de l'opérateur. */
  attend_accord?: boolean;
  /** Le modèle qui a répondu en dernier. */
  modele?: string;
  /** La conversation dont celle-ci est partie (« Repartir d'ici »). */
  branche_de?: string | null;
  /** Le passage où la recherche a trouvé dans le contenu. */
  extrait?: string;
}

export interface ActionProposeeDTO {
  id: string;
  action: string;
  arguments: Record<string, unknown>;
  libelle: string;
}

export interface StatistiqueAvis {
  modele: string;
  moteur: string;
  type_tache: string;
  avis: number;
  utiles: number;
  taux_utile: number | null;
}

export const conversationClient = {
  /** Ce que l'agent peut réellement faire dans le projet lié, mesuré. */
  bilan: (sessionId: string) =>
    fetchJSON<{ mode: string; pret: boolean; lignes: { cle: string; ok: boolean; libelle: string; detail: string }[] }>(
      `/conversation/${encodeURIComponent(sessionId)}/bilan`),
  /** Compile ou teste le projet, par la liste blanche des vérifications. */
  verifier: (sessionId: string) =>
    fetchJSON<VerificationLivraison>(`/conversation/${encodeURIComponent(sessionId)}/verifier`, { method: "POST" }),
  /** Une nouvelle conversation qui reprend les `garder` premiers messages. */
  brancher: (sessionId: string, garder: number) =>
    fetchJSON<{ session_id: string; messages: number }>(`/conversation/${encodeURIComponent(sessionId)}/brancher`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ garder }),
    }),
  /** Remet les fichiers d'avant un tour. Un point de sécurité est posé d'abord. */
  revenir: (sessionId: string, point: string) =>
    fetchJSON<{ point: string; retires: number }>(
      `/conversation/${encodeURIComponent(sessionId)}/points-de-retour/${point}/revenir`, { method: "POST" }),
  /** §9.3 Lot D, item 20 — pouce haut (1) ou bas (-1) sur une réponse. */
  avis: (sessionId: string, messageIndex: number, note: 1 | -1) =>
    fetchJSON<{ id: string; note: number; modele: string; moteur: string }>(
      `/conversation/${encodeURIComponent(sessionId)}/avis`,
      { method: "POST", body: JSON.stringify({ message_index: messageIndex, note }) }),
  /** Les avis déjà donnés dans une conversation, par position de message —
   *  relus à l'ouverture pour que le pouce ne disparaisse pas au rechargement. */
  /** Images jointes à un message : déposées dans le workspace et décrites
   *  par Hermes Eyes ; `annexe` se place devant le message. */
  /** Crée `~/Projects/<nom>`, l'enregistre comme projet validé et le lie
   *  à la conversation — pour qu'une mission ne parte pas sans workspace. */
  creerEspaceMission: (sessionId: string, nom: string) =>
    fetchJSON<{ success: boolean; error?: string; projet_id?: string; nom?: string; chemin?: string }>(
      `/conversation/${encodeURIComponent(sessionId)}/espace-mission`,
      { method: "POST", body: JSON.stringify({ nom }) }),
  /** Le texte d'un PDF ou d'un document Word, lu par le serveur (OCR local pour un scan). */
  lireDocument: (sessionId: string, nom: string, donnees_b64: string) =>
    fetchJSON<{ success: boolean; error?: string; nom?: string; contenu?: string; unites?: number; caracteres?: number;
      chemin?: string | null; scan?: boolean; note?: string }>(
      `/conversation/${encodeURIComponent(sessionId)}/documents`,
      { method: "POST", body: JSON.stringify({ nom, donnees_b64 }) }),
  joindreImages: (sessionId: string, images: { nom: string; donnees_b64: string }[], message: string) =>
    fetchJSON<{ success: boolean; error?: string; annexe?: string;
      images?: { chemin: string; description: string | null; raison: string; modele: string }[] }>(
      `/conversation/${encodeURIComponent(sessionId)}/images`,
      { method: "POST", body: JSON.stringify({ images, message }) }),
  avisDe: (sessionId: string) =>
    fetchJSON<{ session_id: string; avis: Record<string, number> }>(
      `/conversation/${encodeURIComponent(sessionId)}/avis`),
  /** Un fichier produit par un tour, relu dans le projet lié (via Aegis). */
  fichier: (sessionId: string, chemin: string) =>
    fetchJSON<{ success: boolean; error?: string; chemin?: string; taille?: number; tronque?: boolean; contenu?: string }>(
      `/conversation/${encodeURIComponent(sessionId)}/fichier?chemin=${encodeURIComponent(chemin)}`),
  /** Les avis agrégés par modèle, moteur et type de tâche. `taux_utile`
   *  reste `null` sous cinq avis : un seul pouce n'est pas une mesure. */
  avisStatistiques: () =>
    fetchJSON<{ groupes: StatistiqueAvis[] }>("/conversation/avis/statistiques"),
  /** L'archive rendue par ChatGPT ou Claude ; elle ne quitte pas cette machine. */
  importer: async (fichier: File) => {
    const corps = new FormData();
    corps.append("fichier", fichier);
    const res = await fetch(`${API_BASE}/conversation/importer`, { method: "POST", body: corps });
    const r = (await res.json().catch(() => null)) as { success: boolean; error?: string; ajoutees: number; completees: number; deja_la: number } | null;
    if (!r?.success) throw new Error(r?.error ?? `Import refusé (${res.status})`);
    return r;
  },
  /** `ephemere` : gardée en mémoire seulement, effacée quand on la quitte ou après deux heures sans échange. */
  start: (userRequest?: string, ephemere = false) =>
    fetchJSON<{ success: boolean; session_id: string; status: string }>(
      "/conversation/start",
      { method: "POST", body: JSON.stringify({ user_request: userRequest ?? "", ...(ephemere ? { ephemere: true } : {}) }) },
    ),
  sessions: (filtres?: { q?: string; archivees?: "non" | "oui" | "toutes"; projet?: string; limit?: number }) => {
    const p = new URLSearchParams();
    if (filtres?.q) p.set("q", filtres.q);
    if (filtres?.archivees) p.set("archivees", filtres.archivees);
    if (filtres?.projet) p.set("projet", filtres.projet);
    if (filtres?.limit) p.set("limit", String(filtres.limit));
    const qs = p.toString();
    return fetchJSON<{ success: boolean; sessions: ConversationSummaryDTO[]; total: number }>(
      `/conversation/sessions${qs ? `?${qs}` : ""}`);
  },
  /** Renommer (`titre: null` rend le titre dérivé), archiver, épingler. */
  annoter: (sessionId: string, champs: { titre?: string | null; archive?: boolean; epingle?: boolean }) =>
    fetchJSON<{ success: boolean; session: ConversationSummaryDTO }>(
      `/conversation/${encodeURIComponent(sessionId)}`,
      { method: "PATCH", body: JSON.stringify(champs) },
    ),
  /** La conversation telle qu'enregistrée, en Markdown ou JSON. */
  exporter: async (sessionId: string, format: "md" | "json"): Promise<{ nom: string; contenu: Blob }> => {
    const res = await fetch(`${API_BASE}/conversation/${encodeURIComponent(sessionId)}/export?format=${format}`);
    if (!res.ok) throw await refusDe(res);
    const nom = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? `conversation.${format}`;
    return { nom, contenu: await res.blob() };
  },
  /** Erase a conversation, in memory and on disk (HOS-101). Transcripts now
   *  outlive the process, so there has to be a way out of them. */
  remove: (sessionId: string) =>
    fetchJSON<{ success: boolean; deleted: boolean; session_id: string }>(
      `/conversation/${sessionId}`,
      { method: "DELETE" },
    ),
  session: (sessionId: string) =>
    fetchJSON<ConversationSessionDTO>(`/conversation/${sessionId}`),
  message: (sessionId: string, message: string) =>
    fetchJSON<ConversationReplyDTO>("/conversation/message", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, message }),
    }),
  approve: (sessionId: string) =>
    fetchJSON<ConversationReplyDTO>(`/conversation/${sessionId}/approve`, {
      method: "POST",
    }),
  /** Corriger l'agent sans l'arrêter. `recue: false` : rien ne pouvait la recevoir, à envoyer comme un message. */
  /** La réponse à une question que l'agent pose ; `null` la passe. */
  repondre: (sessionId: string, questionId: string, reponse: string | string[] | null) =>
    fetchJSON<{ success: boolean }>(`/conversation/${sessionId}/questions/${questionId}`, { method: "POST", body: JSON.stringify({ reponse }) }),
  orienter: (sessionId: string, texte: string) =>
    fetchJSON<{ recue: boolean }>(`/conversation/${sessionId}/orienter`, { method: "POST", body: JSON.stringify({ texte }) }),
  cancel: (sessionId: string) =>
    fetchJSON<ConversationReplyDTO>(`/conversation/${sessionId}/cancel`, {
      method: "POST",
    }),
  /** Les tours de la conversation (statut, métriques finales) et celui
   *  qui génère encore, s'il y en a un — de quoi s'y rattacher. */
  tours: (sessionId: string) =>
    fetchJSON<{ success: boolean; tours: TourResume[]; actif: TourResume | null }>(
      `/conversation/${sessionId}/tours`),
  /** Idempotent : un tour fini rend son statut sans rien toucher. */
  annulerTour: (sessionId: string, tourId: string) =>
    fetchJSON<{ success: boolean; statut_tour: string | null; deja_fini: boolean }>(
      `/conversation/${sessionId}/tours/${tourId}/annuler`, { method: "POST" }),
  context: (sessionId: string) =>
    fetchJSON<ConversationContextResponseDTO>(`/conversation/${sessionId}/context`),
  /** Chantier Laya : pré-charge le modèle du rôle probable pendant la
   *  frappe. Le backend refuse dès qu'un run tient des ressources. */
  /** Avant l'envoi : la demande mérite-t-elle une mission ? Un avis gradué,
   *  jamais un aiguillage (`backend/conversation/detection_mission.py`). */
  detectionMission: (message: string, signal?: AbortSignal) =>
    fetchJSON<{ success: boolean; verdict: "mission" | "ambigu" | "chat"; confiance: number;
      raisons: string[]; source: string }>(
      "/conversation/detection-mission",
      { method: "POST", body: JSON.stringify({ message }), signal }),
  /** Ouvre l'agent de la conversation d'avance ; avec `modele`, charge aussi le modèle qui répondrait et relit ses
   *  consignes. Sans attente : c'est une avance, jamais une condition de l'envoi. */
  preparer: (sessionId: string, options: { modele?: boolean; role?: string } = {}) =>
    fetchJSON<{ agent: string; modele: string }>(`/conversation/${encodeURIComponent(sessionId)}/preparer`,
      { method: "POST", body: JSON.stringify(options) }),
  /** Les fichiers que `@` propose : projet lié et dossiers ouverts en lecture. */
  mentions: (sessionId: string, q: string, signal?: AbortSignal) =>
    fetchJSON<{ fichiers: MentionDTO[] }>(`/conversation/${encodeURIComponent(sessionId)}/mentions?q=${encodeURIComponent(q)}`, { signal }),
  prechauffer: (message: string) =>
    fetchJSON<{ action: string; raison: string; task_type?: string; model?: string }>(
      "/conversation/prechauffage",
      { method: "POST", body: JSON.stringify({ message }) },
    ),
  /** Chantier Laya : une commande système reconnue par règles, proposée —
   *  jamais exécutée sans confirmation, et Aegis tranche à l'exécution. */
  proposerAction: (message: string) =>
    fetchJSON<{ proposition: ActionProposeeDTO | null }>(
      "/conversation/actions/proposer",
      { method: "POST", body: JSON.stringify({ message }) },
    ),
  confirmerAction: (propositionId: string) =>
    fetchJSON<{
      executed: boolean; verified?: boolean; reason?: string; en_attente_aegis?: boolean;
      mutation?: { verdict?: string; reason?: string };
      verification?: { detail?: string } | null;
    }>(
      `/conversation/actions/${propositionId}/confirmer`,
      { method: "POST" },
    ),
  /** The agent's own slash commands (`/help`, `/model`, `/compress`, ...),
   *  advertised over ACP once a project is linked (HOS-138 bis) — `[]`
   *  before that, never an error. */
  commands: (sessionId: string) =>
    fetchJSON<{ success: boolean; commands: { name: string; description: string; hint?: string }[] }>(
      `/conversation/${sessionId}/commands`,
    ),
  /** Bind (projectId set) or unbind (projectId null) this session's
   *  active workspace. Filesystem tools only appear in the next /stream
   *  call once this has been called with a project that is ACTIVE and
   *  validation_status="valid" — see backend/conversation/routes.py. */
  bindProject: (sessionId: string, projectId: string | null) =>
    fetchJSON<{ success: boolean; session_id: string; active_project_id: string }>(
      `/conversation/${sessionId}/project`,
      { method: "POST", body: JSON.stringify({ project_id: projectId }) },
    ),
};

/** GET /conversation/{id}/context — the conversation's actual linked state
 *  (mission, agents, runtime, model, workspace, security), distinct from
 *  the token-count estimate ContextMeter shows next to the composer. This
 *  endpoint has existed since the conversation subsystem was built and had
 *  no caller anywhere in the Cockpit before the "/context" slash command. */
export interface ConversationContextResponseDTO {
  success: boolean;
  session_id: string;
  error?: string;
  resume?: import("../conversation-stream").ResumeEtat;
  context?: {
    active_goal_id: string | null;
    active_mission_id: string | null;
    active_project_id: string | null;
    active_agents: string[];
    current_runtime: string | null;
    current_model: string | null;
    workspace_status: string | null;
    security_level: string | null;
    recent_events: unknown[];
  };
}
