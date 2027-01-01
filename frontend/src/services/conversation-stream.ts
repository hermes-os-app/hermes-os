/**
 * Streaming client for the Assistant (HOS-074).
 *
 * The Cockpit used to POST `/conversation/message` and wait for the whole
 * answer: on a local model at ~13 tok/s a 400-token reply is 30 s of a
 * bouncing-dots animation with nothing to read. `POST /conversation/stream`
 * returns NDJSON — one `{kind, text}` object per line — carrying the
 * reasoning channel separately from the answer, plus the real routing
 * decision in `X-Hermes-*` headers.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface SouvenirLu { id: string; texte: string; projet?: string | null }

/** The real routing decision behind a reply — the same ModelRouter output
 *  `/chat` exposes, surfaced so the Assistant can answer "why this model?"
 *  with the actual reason rather than a plausible-looking guess. */
export interface StreamRouting {
  session_id: string;
  model: string;
  tier: string;
  role: string;
  reason: string;
  thinking: boolean;
  intent: string;
  /** Type de tâche retenu pour router ce tour, d'où il vient (explicit,
   *  rules, laya, default, payload) et pourquoi — backend/core/
   *  task_type_resolver.py (2026-09-26). Vides sur le chemin harnais. */
  taskType: string;
  taskSource: string;
  taskExplanation: string;
  /** Réglages de raisonnement demandés mais non appliqués : quand un projet
   *  est lié, Hermes Agent (harnais ACP) répond avec son propre réglage. */
  reasoningIgnored: string[];
  /** Qui a répondu : "hermes-agent-acp" (harnais) ou "" (chemin direct,
   *  qui n'envoie pas l'en-tête). Sans lui, l'interrupteur de moteur du
   *  sélecteur ne se voyait nulle part dans la réponse (2026-09-30). */
  runtime: string;
  /** Ce que la décision a réellement retenu — après arbitrage
   *  `ModelRouter.decision_for_role`, jamais un echo du payload envoyé
   *  (2026-09-26, volet frontend du chantier llama.cpp). Vide quand ce
   *  tour n'a aucun réglage de raisonnement (rôle sans reasoning_effort,
   *  ou chemin harnais qui garde son propre raisonnement — HOS-085). */
  reasoningEffort: string;
  /** `undefined` distinct de `0` : `0` est un budget réel envoyé et
   *  utilisé, `undefined` veut dire qu'aucun n'a été retenu pour ce tour. */
  reasoningBudgetTokens?: number;
  /** Identifiant de l'explication enregistrée (2026-09-27) —
   *  GET /explainability/{id} rend les candidats écartés et pourquoi. */
  decisionId?: string;
}

/** The backend percent-encodes a UTF-8 header value (latin-1 headers). */
function decodeHeader(raw: string | null): string {
  if (!raw) return "";
  try { return decodeURIComponent(raw); } catch { return raw; }
}

/** Real, honest estimate (~4 chars/token) of how much of the model's
 *  actual context window this turn used — see the backend's own
 *  ``used_tokens_estimate``/``window`` docstring for why this isn't an
 *  exact token count. */
export interface ContextUsage {
  used_tokens_estimate: number;
  window: number;
  /** Harnais seulement : l'entrée du dernier appel du tour, comptée par
   *  llama-server — ce que la fenêtre de l'agent portait vraiment. 0 ou
   *  absent quand le relais n'a rien vu. */
  used_tokens_mesure?: number;
}

/** Ce que le modèle voit du passé de la conversation (2026-09-28) : les
 *  derniers messages mot pour mot (`gardes`), les plus anciens résumés
 *  en arrière-plan par le service CPU (`resumes`), ceux qui attendent le
 *  prochain résumé et sont transmis tels quels (`en_attente`), et ceux
 *  qu'il ne reçoit plus du tout faute de résumé (`tronques`). */
export interface ResumeEtat {
  gardes: number;
  anciens: number;
  resumes: number;
  en_attente: number;
  tronques: number;
  en_cours: boolean;
  texte?: string;
}

/** One real internet search the model asked for (Assistant chat, real
 *  DuckDuckGo results — see backend/tools/connectors/web_search.py). */
export interface ToolCall {
  id?: string;
  function?: { name: string; arguments?: Record<string, unknown> };
}
export interface ToolResult {
  name: string;
  arguments?: Record<string, unknown>;
  result: string;
}

export interface QuestionPosee { id: string; question: string; choix: string[]; recommande?: string; multiple?: boolean }
export interface QuestionFinie { id: string; question: string; issue: "repondue" | "passee" | "sans_reponse"; reponse: string | string[] | null }

/** Une action qu'Aegis a suspendue pendant ce tour, en attente de
 *  l'opérateur (`backend/security/annonce_accord.py`, 2026-10-08). L'action
 *  reprend telle quelle si elle est accordée par `governanceClient.approve`
 *  — c'est la porte qui attendait qui la relance, pas un nouveau tour. */
export interface AccordDemande {
  approval_id: string;
  action_type: string;
  action: string;
  cible: string;
  raison: string;
  risque: "faible" | "moyen" | "élevé" | string;
  diff: string;
  /** Jusqu'à quand l'action reste suspendue (ISO). */
  expire_le: string;
  reprise: string;
  /** Présent quand un accord pour tout le projet, 30 min, est possible. */
  portee_racine?: string;
  /** Ce que « toujours autoriser » retiendrait : un début de commande ou un dossier. Vide : pas possible. */
  toujours?: string;
}

export interface InspectionContexte {
  chemin: "direct" | "harnais";
  projet: string | null;
  envoye: Record<string, number | boolean>;
  outils_offerts?: string[];
  memoire?: string;
  non_observable?: string;
  /** Harnais : ce que llama-server a compté pendant le tour. */
  mesure?: { prompt_tokens?: number; completion_tokens?: number; appels_modele?: number; debit_tok_s?: number };
  /** Le réglage de raisonnement réellement posé par le relais. */
  reglage_raisonnement?: { think?: boolean | null; reasoning_effort?: string | null; reasoning_budget_tokens?: number | null } | null;
  /** Lot 6 : consignes et documents de l'espace projet réellement injectés. */
  projet_injecte?: import("./client").RapportContexteProjetDTO | null;
  /** Ce que le compilateur de connaissances a injecté à ce tour (souvenirs, notes, documents). */
  connaissances_injectees?: {
    envoye_ce_tour?: boolean; souvenirs_servis?: string[];
    elements?: { id: string; genre: string; etat: string; raison?: string; source?: { memory_id?: string } }[];
  } | null;
}

/** Une écriture annoncée par un outil, relue sur le disque : `existe`
 *  `null` quand le chemin sort du workspace et n'a pas été regardé. */
/** L'écart du tour, relevé sur le disque (`points_de_retour`). */
export interface Livraison {
  point: string;
  crees: string[];
  modifies: string[];
  supprimes: string[];
  /** Paires (ancien, nouveau chemin) au contenu identique, présentes aussi dans `supprimes` et `crees`. */
  deplaces?: [string, string][];
  tronque?: boolean;
  total?: number;
}

/** La liste `todo` de l'agent, telle qu'il la tient. */
export interface PlanAgent {
  etapes: { texte: string; statut: string }[];
}

export interface VerificationLivraison {
  ran: boolean;
  runner?: string;
  passed?: boolean;
  exit_code?: number | null;
  verdict?: string;
  reason?: string;
  duree_s?: number;
  sortie?: string;
}

/** Une réussite annoncée alors que la dernière commande du tour a échoué. */
export interface EchecTu { phrase: string; panne: string }
/** Les `fichier:ligne` cités par un contrôle de sécurité, relus sur le disque. */
export interface ReferencesRelues { justes: number; fausses: string[] }

export interface FichierVerifie {
  chemin: string;
  existe: boolean | null;
  octets?: number;
  raison?: string;
  /** Modifié pendant le tour (date de modification sur le disque). */
  modifie?: boolean;
  /** Hors du workspace — relu sur la machine (Omarchy, ou un chemin que
   *  l'agent a cru écrire depuis son conteneur). */
  hote?: boolean;
}

export interface AccordTranche {
  approval_id: string;
  issue: "approved" | "refused" | "expired" | string;
  detail: string;
}

/** Une valeur de mesure avec sa nature (`backend/conversation/metriques_tour.py`) :
 *  `mesuree` = comptée par le runtime, `estimee` = calculée par Hermes OS
 *  (méthode dans `source`), `indisponible` = aucune source honnête. */
export interface ValeurMesure {
  valeur: number | null;
  nature: "mesuree" | "estimee" | "indisponible";
  source?: string;
}

/** Où le contexte sera compacté sans qu'on le demande — calculé par le
 *  code de Hermes Agent (`backend/conversation/compaction.py`), ou par
 *  Hermes OS pour le chemin direct. */
export interface SeuilCompaction {
  jetons: number;
  pourcentage: number;
  source: string;
}

/** Un résumé de compaction observé pendant le tour (compté par le relais). */
export interface CompactionObservee {
  entree?: number;
  sortie?: number;
  duree_s?: number;
}

/** Pendant le tour, chaque seconde au plus. */
export interface MetriquesVives {
  debit_generation: ValeurMesure;
  contexte: ValeurMesure;
  fenetre: number | null;
  outils_en_cours: number;
  appels_modele: number;
  /** Présent tant que l'agent résume son historique : depuis combien de secondes. */
  compaction_en_cours_s?: number;
  /** Présent tant que le modèle écrit un appel d'outil pas encore complet. */
  ecriture_outil_octets?: number;
  /** Jetons de prompt lus, total : le silence avant le premier jeton. */
  relecture?: [number, number];
  seuil_compaction?: SeuilCompaction | null;
}

/** À la fin du tour — remplace toute estimation vive. */
export interface MetriquesFinales {
  fenetre: number | null;
  entree: ValeurMesure;
  entree_cumulee?: ValeurMesure | null;
  sortie: ValeurMesure;
  ttft_s: ValeurMesure;
  premier_raisonnement_s?: ValeurMesure | null;
  debit_generation: ValeurMesure;
  duree_tour_s: ValeurMesure;
  debit_global: ValeurMesure;
  temps_outils_s?: ValeurMesure | null;
  contexte: ValeurMesure;
  contexte_pic?: ValeurMesure | null;
  appels_modele: number;
  fragments_contenu: number;
  compactions?: CompactionObservee[] | null;
  seuil_compaction?: SeuilCompaction | null;
}

export type StatutTour = "en_cours" | "termine" | "erreur" | "annule" | "interrompu";

/** Le tour côté backend (`backend/conversation/tours.py`) : il vit sans
 *  le client, qui peut s'en détacher et s'y rattacher au curseur `seq`. */
export interface TourResume {
  tour_id: string;
  session_id: string;
  statut: StatutTour;
  runtime: string;
  modele: string;
  seq: number;
  debut: string | null;
  fin: string | null;
  raison_fin: string;
  message_index: number | null;
  routage: Record<string, string>;
  metriques?: MetriquesFinales | MetriquesVives | null;
}

export interface StreamHandlers {
  onRouting?: (routing: StreamRouting) => void;
  /** §9.4 : le routage a changé en cours de tour — l'accord cloud refusé,
   *  le tour repasse en local. Les en-têtes annonçaient le cloud. */
  onReroute?: (routing: Pick<StreamRouting, "model" | "role" | "tier" | "reason" | "runtime">) => void;
  onThinking?: (text: string) => void;
  onContent?: (text: string) => void;
  /** The model asked to call a tool (currently only `web_search`) — fires
   *  before the tool actually runs. */
  onToolCall?: (calls: ToolCall[]) => void;
  /** The tool actually ran and this is its real result, fed back to the
   *  model for its next turn. */
  onToolResult?: (results: ToolResult[]) => void;
  /** Terminal signal from the server, carrying the analysed intent and
   *  real context-window usage for this turn. */
  onDone?: (payload: {
    session_id: string;
    intent?: { type: string; confidence: number; domain: string };
    context?: ContextUsage;
    resume?: ResumeEtat;
    /** Position de la réponse enregistrée — ce à quoi l'avis de
     *  l'opérateur se rattache (§9.3 Lot D, item 20). */
    messageIndex?: number;
    /** Ce que le tour a réellement envoyé, et ce qui reste hors de vue
     *  (`_inspection_directe`/`_inspection_harnais` côté serveur). */
    inspection?: InspectionContexte;
    /** Les écritures du tour, relues sur le disque après coup. */
    fichiers?: FichierVerifie[];
    livraison?: Livraison;
    /** La vérification que la réponse annonce dans un tour sans aucun outil. */
    sansOutil?: string;
    echecTu?: EchecTu;
    references?: ReferencesRelues;
    /** Les souvenirs partis avec ce tour. */
    souvenirs?: SouvenirLu[];
    plan?: PlanAgent;
    metriques?: MetriquesFinales;
  }) => void;
  onError?: (message: string) => void;
  /** Une attente d'avant le premier mot (carte, chargement du modèle),
   *  dite par le serveur pour le déroulé du tour. */
  /** `attente` : secondes avant le premier mot, d'après les derniers tours du même modèle. */
  onEtape?: (texte: string, attente?: number | null) => void;
  /** Une boucle d'outils repérée par Hermes OS — un signal, le tour
   *  continue (`backend/agents/boucles_outils.py`). */
  onBoucle?: (boucle: { motif: string; outils: string[]; nombre: number }) => void;
  /** Aegis suspend une action et attend l'opérateur. */
  onPlan?: (plan: PlanAgent) => void;
  onApprovalRequired?: (accord: AccordDemande) => void;
  /** La question cite un dossier que l'assistant ne voit pas : l'écran propose de l'ouvrir en lecture. */
  onAccesDossier?: (dossiers: { chemin: string; nom: string; refus?: string; ecriture?: boolean }[]) => void;
  /** L'agent pose une question et attend : des choix cliquables, ou les mots de l'opérateur. */
  onQuestion?: (q: QuestionPosee) => void;
  onQuestionFinie?: (f: QuestionFinie) => void;
  /** L'agent a reçu une consigne envoyée pendant qu'il travaillait (`conversationClient.orienter`). */
  onConsigne?: (texte: string) => void;
  /** La demande est tranchée : l'action reprend, ou n'aura pas lieu. */
  onApprovalResolved?: (issue: AccordTranche) => void;
  /** Premier morceau reçu du modèle (raisonnement ou réponse) : la mesure
   *  « transcription → premier jeton » s'arrête là. */
  onFirstChunk?: () => void;
  /** Le tour backend qui porte cette réponse — premier événement du flux. */
  onTour?: (tour: TourResume) => void;
  onMetriques?: (m: MetriquesVives) => void;
  /** Le tour est clos côté backend, avec son statut réel. */
  onTourFin?: (fin: { statut: StatutTour; raison: string; metriques: MetriquesFinales | null; message_index: number | null }) => void;
  /** Le dernier `seq` reçu : le curseur d'une reprise. */
  onSeq?: (seq: number) => void;
}

export interface StreamRequest {
  sessionId: string;
  message: string;
  agent?: string;
  taskType?: string;
  /** A real config/models.yaml role (HOS-075) forcing the model choice —
   *  "auto" or omitted keeps automatic ModelRouter selection. */
  role?: string;
  /** Forces the reasoning channel on/off regardless of the task type's own
   *  policy — undefined keeps that policy. */
  thinking?: boolean;
  /** Independent of `role`/`thinking` (2026-09-26, Model Picker §12): an
   *  override of the *same* model's own reasoning_effort/budget, only
   *  meaningful together with `role` — the model never changes because of
   *  these two. */
  reasoningEffort?: string;
  reasoningBudgetTokens?: number;
  /** true = chemin direct même quand le harnais est prêt (interrupteur de
   *  l'Assistant) ; le backend ne peut que retirer le harnais, jamais
   *  l'imposer. */
  direct?: boolean;
  /** §9.4 : `<service>:<modèle>`, servi par Hermes Agent après accord. */
  modeleCloud?: string;
  /** Mode Plan : l'agent lit et propose, ses écritures sont refusées. */
  plan?: boolean;
  /** Un contrôle de sécurité du projet lié : une session d'agent à part, qui lit et ne modifie rien. */
  audit?: boolean;
  /** Comment répondre : `court`, `explique`, `apprentissage`. Absent : normal. */
  style?: string;
  /** Aborting mid-stream is a first-class action, not an error: the backend
   *  persists whatever was generated, so the transcript stays truthful. */
  signal?: AbortSignal;
}

/** Un tour génère déjà dans cette conversation (409) : on s'y rattache
 *  plutôt que d'en lancer un second qui écrirait par-dessus. */
export class TourOccupeError extends Error {
  constructor(message: string, public tourId: string | null) {
    super(message);
    this.name = "TourOccupeError";
  }
}

export async function streamConversation(
  {
    sessionId, message, agent, taskType, role, thinking,
    reasoningEffort, reasoningBudgetTokens, direct, modeleCloud, plan, audit, style, signal,
  }: StreamRequest,
  handlers: StreamHandlers,
): Promise<void> {
  const response = await fetch(`${API_BASE}/conversation/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      message,
      ...(agent ? { agent } : {}),
      ...(taskType ? { task_type: taskType } : {}),
      ...(role ? { role } : {}),
      ...(thinking !== undefined ? { thinking } : {}),
      ...(reasoningEffort ? { reasoning_effort: reasoningEffort } : {}),
      ...(reasoningBudgetTokens !== undefined ? { reasoning_budget_tokens: reasoningBudgetTokens } : {}),
      ...(direct ? { harnais: false } : {}),
      ...(modeleCloud ? { modele_cloud: modeleCloud } : {}),
      ...(plan ? { plan: true } : {}),
      ...(audit ? { audit: true } : {}),
      ...(style ? { style } : {}),
    }),
    signal,
  });

  if (response.status === 409) {
    const corps = await response.json().catch(() => ({}));
    throw new TourOccupeError(String(corps.error ?? "un tour est déjà en cours"), corps.tour_id ?? null);
  }
  if (!response.ok || !response.body) {
    const detail = await response.text().catch(() => response.statusText);
    throw new Error(`Hermes n'a pas pu répondre (${response.status}) : ${detail}`);
  }

  const rawBudget = response.headers.get("X-Hermes-Reasoning-Budget");
  handlers.onRouting?.({
    session_id: response.headers.get("X-Hermes-Session") ?? sessionId,
    model: response.headers.get("X-Hermes-Model") ?? "",
    tier: response.headers.get("X-Hermes-Tier") ?? "",
    role: response.headers.get("X-Hermes-Role") ?? "",
    reason: decodeHeader(response.headers.get("X-Hermes-Reason")),
    thinking: response.headers.get("X-Hermes-Thinking") === "true",
    intent: response.headers.get("X-Hermes-Intent") ?? "",
    taskType: response.headers.get("X-Hermes-Task-Type") ?? "",
    taskSource: response.headers.get("X-Hermes-Task-Source") ?? "",
    taskExplanation: decodeHeader(response.headers.get("X-Hermes-Task-Explanation")),
    reasoningIgnored: (response.headers.get("X-Hermes-Reasoning-Ignored") ?? "").split(",").filter(Boolean),
    runtime: response.headers.get("X-Hermes-Runtime") ?? "",
    reasoningEffort: response.headers.get("X-Hermes-Reasoning-Effort") ?? "",
    reasoningBudgetTokens: rawBudget ? Number(rawBudget) : undefined,
    decisionId: response.headers.get("X-Hermes-Decision-Id") ?? "",
  });

  await lireFlux(response.body, sessionId, handlers);
}

/** Se rattacher à un tour qui génère encore (ou le rejouer) depuis le
 *  curseur `depuis` : aucun événement reçu deux fois. Une déconnexion
 *  n'annule jamais le tour — seul `annulerTour` le fait. */
export async function reprendreTour(
  sessionId: string, tourId: string, depuis: number, handlers: StreamHandlers, signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(
    `${API_BASE}/conversation/${encodeURIComponent(sessionId)}/tours/${encodeURIComponent(tourId)}/flux?depuis=${depuis}`,
    { signal },
  ).catch((err) => {
    if ((err as Error)?.name === "AbortError") return null;
    throw err;
  });
  if (!response) return;
  if (!response.ok || !response.body) {
    throw new Error(`reprise du tour impossible (${response.status})`);
  }
  await lireFlux(response.body, sessionId, handlers);
}

async function lireFlux(body: ReadableStream<Uint8Array>, sessionId: string, handlers: StreamHandlers): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  // A network chunk can split a line anywhere, so the tail is held back
  // until its newline arrives — parsing a half-line would drop tokens.
  let buffer = "";
  let premier = false;

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        if (!line.trim()) continue;
        let event: {
          kind: string; text?: string; attente_s?: number | null; error?: string; session_id?: string;
          dossiers?: { chemin: string; nom: string; refus?: string; ecriture?: boolean }[]; consigne?: { texte: string };
          question?: QuestionPosee & QuestionFinie;
          intent?: { type: string; confidence: number; domain: string };
          context?: ContextUsage; tool_calls?: unknown[]; resume?: ResumeEtat;
          message_index?: number | null;
          approval?: AccordDemande & AccordTranche;
          inspection?: InspectionContexte;
          fichiers?: FichierVerifie[];
          livraison?: Livraison | null;
          sans_outil?: string | null;
          echec_tu?: EchecTu | null;
          references?: ReferencesRelues | null;
          souvenirs?: SouvenirLu[] | null;
          plan?: PlanAgent | null;
          boucle?: { motif: string; outils: string[]; nombre: number };
          routage?: Pick<StreamRouting, "model" | "role" | "tier" | "reason" | "runtime">;
          seq?: number;
          metriques?: MetriquesFinales | null;
          statut?: StatutTour;
          raison?: string;
        };
        try {
          event = JSON.parse(line);
        } catch {
          continue;
        }
        if (typeof event.seq === "number") handlers.onSeq?.(event.seq);
        if ((event.kind === "thinking" || event.kind === "content") && !premier) {
          premier = true;
          handlers.onFirstChunk?.();
        }
        switch (event.kind) {
          case "plan":
            if (event.plan) handlers.onPlan?.(event.plan);
            break;
          case "approval_required":
            if (event.approval) handlers.onApprovalRequired?.(event.approval);
            break;
          case "approval_resolved":
            if (event.approval) handlers.onApprovalResolved?.(event.approval);
            break;
          case "thinking":
            handlers.onThinking?.(event.text ?? "");
            break;
          case "content":
            handlers.onContent?.(event.text ?? "");
            break;
          case "tool_calls":
            handlers.onToolCall?.((event.tool_calls ?? []) as ToolCall[]);
            break;
          case "tool_result":
            handlers.onToolResult?.((event.tool_calls ?? []) as ToolResult[]);
            break;
          case "done":
            handlers.onDone?.({
              session_id: event.session_id ?? sessionId,
              intent: event.intent,
              context: event.context,
              resume: event.resume,
              messageIndex: event.message_index ?? undefined,
              inspection: event.inspection,
              fichiers: event.fichiers,
              metriques: event.metriques ?? undefined,
              livraison: event.livraison ?? undefined,
              sansOutil: event.sans_outil ?? undefined,
              echecTu: event.echec_tu ?? undefined,
              references: event.references ?? undefined,
              souvenirs: event.souvenirs ?? undefined,
              plan: event.plan ?? undefined,
            });
            break;
          case "tour":
            handlers.onTour?.(event as unknown as TourResume);
            break;
          case "metriques":
            handlers.onMetriques?.(event as unknown as MetriquesVives);
            break;
          case "tour_fin":
            handlers.onTourFin?.({
              statut: event.statut ?? "termine", raison: event.raison ?? "",
              metriques: event.metriques ?? null, message_index: event.message_index ?? null,
            });
            break;
          case "error":
            handlers.onError?.(event.error ?? event.text ?? "erreur inconnue");
            break;
          case "tool_loop":
            if (event.boucle) handlers.onBoucle?.(event.boucle);
            break;
          case "question_asked":
            if (event.question) handlers.onQuestion?.(event.question);
            break;
          case "question_answered":
            if (event.question) handlers.onQuestionFinie?.(event.question);
            break;
          case "consigne":
            if (event.consigne) handlers.onConsigne?.(event.consigne.texte);
            break;
          case "acces_dossier":
            if (event.dossiers?.length) handlers.onAccesDossier?.(event.dossiers);
            break;
          case "etape":
            handlers.onEtape?.(event.text ?? "", event.attente_s);
            break;
          case "routage":
            if (event.routage) handlers.onReroute?.(event.routage);
            break;
        }
      }
    }
  } catch (err) {
    // An abort is the user pressing stop — the caller decides what that
    // means, and it must not surface as a failure.
    if ((err as Error)?.name === "AbortError") return;
    throw err;
  } finally {
    reader.releaseLock?.();
  }
}
