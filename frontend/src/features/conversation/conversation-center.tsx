"use client";

import { useQuery } from "@tanstack/react-query";
import { nomModele } from "@/lib/noms";
import { explainabilityClient } from "@/services/client";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import {
  BookmarkPlus, Brain, Check, ChevronDown, Copy, Files, GitBranch, ListChecks, ListTree, Mic, Pencil, RefreshCw, Rocket, ScanSearch, Search, SearchCheck, ShieldCheck, Split, ThumbsDown, ThumbsUp, Volume2, 
} from "lucide-react";
import { ALLURES, activiteDOutil, detailDOutil, modeleDEtape, type Activite } from "./orbe-allures";
import { FondJarvis } from "./fond-jarvis";
import { formeDActivite } from "./forme-activite";
import { Condensation, motsCondenses } from "@/components/braise/condensation";
import { Essaim, type Forme } from "@/components/braise/essaim";
import { useTelephone } from "@/hooks/use-telephone";
import { REPONSE_EN_COURS } from "@/lib/operateur-etats";
import { ouvrirJarvis } from "./mode-jarvis";
import { conversationClient, executionsClient, governanceClient, projectsClient, type ActionProposeeDTO, type ProjectDTO } from "@/services/client";
import {
  streamConversation, reprendreTour, TourOccupeError, type MetriquesFinales, type MetriquesVives,
  type Livraison, type PlanAgent, type StatutTour, type StreamHandlers, type ContextUsage, type FichierVerifie, type InspectionContexte, type QuestionFinie, type ResumeEtat, type StreamRouting,
} from "@/services/conversation-stream";
import { useAgentSkills, useConversationCommands, useSystemModelRoles } from "@/hooks/use-api";
import { useProjetLie } from "@/hooks/use-projet-lie";
import { useCockpitStore } from "@/hooks/use-store";
import { postureDOutil } from "@/lib/operateur-activites";
import { MarkdownMessage } from "./markdown-message";
import { ModelPicker, type ModelSelection } from "./model-picker";
import { attenteDuTour, InspecteurTour, JaugeContexte, seuilEffectif, statutUnifie } from "./mesures-tour";
import { BarreConversations } from "./barre-conversations";
import { useBrouillons } from "./brouillons";
import { Composeur } from "./composeur";
import { EchecDuTour } from "./echec-du-tour";
import { EnTeteConversation } from "./en-tete";
import { FichiersDuFil, fichiersDuFil } from "./fichiers-conversation";
import { FileAttente, type EnFile } from "./file-attente";
import { suiteProbable } from "./suggestion";
import { useSetReflexionModele } from "@/hooks/use-reflexion-modele";
import { ResumeBadge } from "./resume-badge";
import {
  agentCommandsToSlashCommands, ContextPanel, HelpPanel, SessionPicker,
  skillsToSlashCommands, type SlashCommand,
} from "./slash-commands";
import { AttachButton, AttachmentChips, buildAttachmentPreamble, lireFichiers, type Attachment } from "./attachments";
import { separerPieces } from "./pieces-du-message";
import { WebPreviewPanel } from "./web-preview";
import { VoiceButton } from "./voice-input";
import { ChoixModeVocal, MicroAssistant, PanneauVoix, SousTitres, useVoixAssistant } from "./voix-assistant";
import { CartesVivantes } from "./cartes-vivantes";
import { AppelsOutils, enVerbe, fichiersProduits, LigneDeGeste, type AppelOutil } from "./rendu-outils";
import { CeQuiAServi } from "./ce-qui-a-servi";
import { CarteAccesDossier, type DossierDemande } from "./carte-acces-dossier";
import { citation, Commenter, LignesCommentables } from "./commenter-ligne";
import { GaleriePages } from "./galerie-pages";
import { ToutCeQuiTourne } from "./tout-ce-qui-tourne";
import { OuTuEnEtais, ResumerDici } from "./reprise";
import { PlanAAnnoter } from "./plan-a-annoter";
import { ModeDAccord, useStyleDeReponse } from "./mode-accord";
import { ModificationsDuFil } from "./modifications-du-fil";
import { CarteAccord, type AccordEntry } from "./accord-aegis";
import { CarteQuestion, ChoisirDansLeFil, type QuestionEntry } from "./question-a-choix";
import { DerouleDuTour, type EtapeTour, type GenreEtape, type MesuresTour } from "./deroule-du-tour";
import { COMMANDES_SLASH, reconnaitreSlash, type CommandeControle } from "@/features/voice/commandes-controle";
import type { MesureTranscription } from "@/features/voice/conversation-vocale";
import { RailPanel, Placeholder } from "./rail-primitives";
import { ProjectPanel } from "./project-panel";
import { RappelPropose } from "./rappel-propose";
import { SouvenirsUtilises } from "./souvenirs-utilises";
import { BilanAtelier, CarteLivraison, DireSansOutil, EchecTu, ReferencesRelues, EditionMessage, PlanDeLAgent, planInacheve } from "./preuve-du-tour";
import { clesClient } from "@/services/cles-client";
import { assistantClient, raisonDuRefus, type GenreSuite } from "@/services/api/assistant";
import { EnTrainDEcrire } from "./blocs-dessines";
import { CorpsDeReponse, PassageSelectionne, Sommaire } from "./lecture-du-fil";
import {
  DocumentVivant, PanneauCorrections, PanneauTravaux, PendantTonAbsence, PreuveEnImage, RetenirCorrection, toucheUnePage, useTravaux,
} from "./suites";
import { Aparte } from "./aparte";
import { lireSuite, type Suite } from "./suites-commandes";

/**
 * Assistant Hermes (HOS-074) — conversation-first console.
 *
 * Rebuilt from a blocking chat that could not stream, had no memory of its
 * own conversation (the backend only ever sent `[system, user]` to the
 * model), rendered replies through `dangerouslySetInnerHTML` + a two-line
 * regex, and offered no way to stop a running generation.
 *
 * Layout is deliberately conversation-first: the transcript owns the width,
 * and the context rail is collapsible rather than a permanent wall of
 * widgets — the panels only carry data that is genuinely real (runtime and
 * VRAM from HOS-072, routing decision from the ModelRouter headers). Real
 * tool calls are visible in the transcript (web_search since HOS-078,
 * workspace_* filesystem tools since the Workspace/Filesystem tool layer) —
 * a tool_calls chip is never invented; it only ever appears once the
 * backend actually reports one, and its result line is never shown until
 * the backend actually reports that too.
 */

interface SearchEntry {
  query: string;
  result?: string;
}

/** One real tool call the model made this turn (any tool other than
 *  web_search, which keeps its own SearchEntry/searches rendering above).
 *  `result` is undefined until the backend reports the tool actually
 *  finished. Rendu par famille depuis le 2026-10-08 (`rendu-outils.tsx`). */
type ToolCallEntry = AppelOutil;

/** Ce que l'historique garde d'une réponse (`ConversationManager.get_history`). */
interface Provenance {
  model?: string;
  role?: string;
  runtime?: string;
  task_type?: string;
  intent?: string;
  outils?: string[];
  accords?: { approval_id: string; action: string; cible: string; issue: string }[];
  fichiers?: FichierVerifie[];
  livraison?: Livraison;
  plan?: PlanAgent;
  sans_outil?: string;
  echec_tu?: import("@/services/conversation-stream").EchecTu;
  references?: import("@/services/conversation-stream").ReferencesRelues;
  souvenirs?: import("@/services/conversation-stream").SouvenirLu[];
  cartes?: import("./cartes-vivantes").CarteVivante[];
  debut_final?: number;
  consignes?: string[];
  questions?: QuestionFinie[];
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  /** Real internet searches the model asked for this turn (HOS-078), in
   *  order — `result` is undefined until the search actually completes. */
  searches?: SearchEntry[];
  /** Real non-search tool calls this turn (workspace_list/read/write/...),
   *  in order — `result` is undefined until the tool actually finishes. */
  toolCalls?: ToolCallEntry[];
  routing?: StreamRouting;
  context?: ContextUsage;
  resume?: ResumeEtat;
  attachments?: Attachment[];
  timestamp: string;
  /** Set when the user stopped generation — the partial answer is real and
   *  kept, but must not read as a complete reply. */
  interrupted?: boolean;
  error?: string;
  /** Chantier Laya : commande système reconnue, offerte à la confirmation. */
  proposition?: ActionProposeeDTO;
  /** Les dossiers cités que l'assistant ne voit pas : à ouvrir d'un clic. */
  acces?: DossierDemande[];
  /** Ce que l'opérateur a ajouté pendant que la réponse s'écrivait, et que l'agent a reçu. */
  consignes?: string[];
  /** Les questions que l'agent a posées pendant ce tour, et ce qui a été répondu. */
  questions?: QuestionEntry[];
  /** Position de la réponse enregistrée côté serveur (item 20) ; absente
   *  tant que le tour n'est pas fini. */
  messageIndex?: number;
  /** Les actions qu'Aegis a suspendues pendant ce tour (2026-10-08). */
  approvals?: AccordEntry[];
  /** Le déroulé du tour en direct, et ses latences mesurées. */
  etapes?: EtapeTour[];
  mesures?: MesuresTour;
  /** Ce que le tour a envoyé, et ce qui reste hors de vue. */
  inspection?: InspectionContexte;
  /** Relue de l'historique : la provenance enregistrée d'une réponse. */
  provenance?: Provenance;
  /** L'avis déjà donné, relu au chargement. */
  avisInitial?: 1 | -1;
  /** Les écritures du tour relues sur le disque (serveur). */
  fichiers?: FichierVerifie[];
  livraison?: Livraison;
  sansOutil?: string;
  echecTu?: import("@/services/conversation-stream").EchecTu;
  references?: import("@/services/conversation-stream").ReferencesRelues;
  souvenirs?: import("@/services/conversation-stream").SouvenirLu[];
  cartes?: import("./cartes-vivantes").CarteVivante[];
  /** Où commence la réponse après le dernier outil ; avant, l'agent racontait ce qu'il faisait. */
  debutFinal?: number;
  plan?: PlanAgent;
  /** Le tour backend qui porte cette réponse (`tours.py`) et son statut
   *  réel — la source de l'état affiché, jamais une déduction du flux. */
  tourId?: string;
  statutTour?: StatutTour;
  raisonFin?: string;
  /** Pendant le tour (estimations étiquetées), puis les finales qui les
   *  remplacent. */
  metriquesVives?: MetriquesVives;
  metriques?: MetriquesFinales | null;
  /** Avis de la détection d'avant l'envoi : demande ambiguë, la
   *  suggestion de mission reste visible sous elle. */
  suggestionMission?: boolean;
}

/** Une demande qui mériterait une mission plutôt qu'un tour de chat :
 *  longue, ou découpée en étapes. Une suggestion, jamais un aiguillage. */
function demandeLongue(texte: string): boolean {
  const etapes = (texte.match(/^\s*(\d+[.)]|[-*•])\s+/gm) ?? []).length;
  return texte.length > 600 || etapes >= 3
    || /\b(puis|ensuite|et enfin|étape par étape|plusieurs fichiers|toute l'application|de bout en bout)\b/i.test(texte) && texte.length > 200;
}

const AUTO_SELECTION: ModelSelection = { role: "" };


/** Le préfixe posé par le backend (`conversation/ephemere.py`). */
const estEphemere = (id: string) => id.startsWith("conv_eph_");
const SESSION_STORAGE_KEY = "hermes.assistant.session";

const brouillonDe = (id: string) => useBrouillons.getState().brouillons[id]?.texte ?? "";

const uid = () => `m_${Math.random().toString(36).slice(2, 10)}`;


const DEPART: Record<GenreSuite, string> = {
  fond: "Lancé à côté. Tu peux continuer ici, je te préviens à la fin.",
  objectif: "Objectif posé : l'agent continue tour après tour, puis vérifie. Tu peux l'arrêter dans le panneau.",
  repete: "Programmé, pour 30 jours au plus.",
  surveille: "Je surveille, et je te préviens quand ça arrive.",
  relecture: "Relecture lancée à côté : elle vérifie sans croire la réponse.",
};

export default function ConversationCenter() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  /** Les messages écrits pendant un tour : envoyés un par un quand il finit, plutôt
   *  que refusés. Stop vide la file : une consigne d'arrêt n'a pas de suite cachée. */
  const [fileAttente, setFileAttente] = useState<EnFile[]>([]);
  /** Pendant une correction, la file attend que l'ancien tour soit vraiment clos côté serveur. */
  const [filePause, setFilePause] = useState(false);
  // Lu par `send` au moment d'envoyer : « Exécuter le plan » quitte le mode et envoie d'un geste.
  const [modePlan, setModePlanEtat] = useState(false);
  const modePlanRef = useRef(false);
  const setModePlan = useCallback((actif: boolean) => { modePlanRef.current = actif; setModePlanEtat(actif); }, []);
  // L'orbe : ce que le tour fait **maintenant**, posé par les événements du
  // flux, et l'élément dont elle prend la place.
  const [activite, setActivite] = useState<Activite>("repos");
  const [detailActivite, setDetailActivite] = useState("");
  const minuteurOrbe = useRef<number | undefined>(undefined);
  const differeOrbe = useRef<number | undefined>(undefined);
  const poseeOrbe = useRef<{ a: Activite; t: number }>({ a: "repos", t: 0 });
  /** Pose une activité ; `puis`, elle cède la place après `ms` si rien ne l'a remplacée. */
  const activer = useCallback((a: Activite, detail = "", puis?: { a: Activite; ms: number }) => {
    window.clearTimeout(minuteurOrbe.current);
    window.clearTimeout(differeOrbe.current);
    poseeOrbe.current = { a, t: performance.now() };
    setActivite(a);
    setDetailActivite(detail);
    if (puis) minuteurOrbe.current = window.setTimeout(() => {
      setActivite((cur) => (cur === a ? puis.a : cur));
      setDetailActivite("");
    }, puis.ms);
  }, []);
  /** Le raisonnement et l'écriture ne recouvrent jamais une attente d'accord. */
  const activerSiLibre = useCallback((a: Activite) => {
    const appliquer = () => {
      setActivite((cur) => (cur === "accord" || cur === a ? cur : a));
      setDetailActivite((d) => (d ? "" : d));
    };
    // Un outil qui répond en 20 ms (`skill_view`, `omarchy_layout`) passait
    // de « lit… » à « réfléchit… » avant qu'un œil ne le voie (mesuré au
    // navigateur le 2026-10-08) : une activité d'outil tient 0,9 s au moins.
    const reste = 900 - (performance.now() - poseeOrbe.current.t);
    window.clearTimeout(differeOrbe.current);
    if (reste > 0 && !["repos", "chargement", "routage", "raisonnement", "redaction"].includes(poseeOrbe.current.a)) {
      differeOrbe.current = window.setTimeout(appliquer, reste);
    } else appliquer();
  }, []);
  const signalerOperateur = useCockpitStore((s) => s.signalerOperateur);
  const tairelOperateur = useCockpitStore((s) => s.tairelOperateur);
  const [sessionId, setSessionId] = useState<string>("");
  const [styleReponse, setStyleReponse] = useStyleDeReponse(sessionId);
  const styleRef = useRef(styleReponse);
  styleRef.current = styleReponse;
  const [filPret, setFilPret] = useState(false);
  const telephone = useTelephone();
  const [error, setError] = useState<string | null>(null);
  // Écran étroit : le volet passe par-dessus la conversation, il ne s'ouvre donc que sur demande.
  const [railOpen, setRailOpen] = useState(() => typeof window === "undefined" || window.innerWidth >= 1024);
  /** La barre des conversations : ouverte par défaut sur grand écran, son
   *  état retenu d'une visite à l'autre. */
  const [barreOuverte, setBarreOuverte] = useState(() =>
    typeof window === "undefined" ? true
      : window.innerWidth >= 768 && window.localStorage.getItem("hermes.barreConversations") !== "0");
  // Sur téléphone elle recouvre la conversation, et le bouton du volet avec : toujours fermée à l'arrivée, rien de retenu.
  useEffect(() => { if (window.innerWidth >= 768) window.localStorage.setItem("hermes.barreConversations", barreOuverte ? "1" : "0"); }, [barreOuverte]);
  /** La détection d'avant l'envoi a vu une mission : le choix est proposé
   *  avant toute génération, la demande reste dans le composeur. */
  const [propositionMission, setPropositionMission] = useState<{ texte: string; raisons: string[]; confiance: number } | null>(null);
  /** Envoi confirmé « au chat » après une proposition : pas de seconde détection. */
  const sansDetectionRef = useRef(false);
  /** Incrémenté à chaque fin de tour : la barre relit titres et ordre. */
  const [versionListe, setVersionListe] = useState(0);
  /** Le titre choisi par l'opérateur ; vide, celui du premier message. */
  const [titreChoisi, setTitreChoisi] = useState("");
  const [selection, setSelection] = useState<ModelSelection>(AUTO_SELECTION);
  const setReflexionModele = useSetReflexionModele();
  const [sessionPickerOpen, setSessionPickerOpen] = useState(false);
  const [contextPanelOpen, setContextPanelOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [lecture, setLecture] = useState<string[]>([]);
  const [webPreviewOpen, setWebPreviewOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  /** Le dernier `seq` reçu du tour en cours : le curseur d'une reprise. */
  const seqRef = useRef(0);
  // `rattacher` est déclaré avant les gestionnaires de flux, qui dépendent
  // de `noter` (section Sending) : même motif que `noterRef`.
  const gestionnairesRef = useRef<(id: string, parler: boolean) => StreamHandlers>(() => ({}));
  const endRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  /** Suppresses auto-scroll once the user scrolls up to read back — being
   *  yanked to the bottom mid-read is the classic streaming-chat annoyance. */
  const pinnedRef = useRef(true);
  // La voix envoie par `send` et interrompt par `stop`, déclarés plus bas :
  // des refs plutôt qu'un ordre de déclaration qui tordrait le fichier.
  const sendRef = useRef<(text: string, mesure?: MesureTranscription) => void>(() => {});

  // Un brouillon retrouvé n'est pas une lettre tapée : ouvrir l'onglet chargeait 14 Gio pour un texte oublié.
  const [restaure, setRestaure] = useState("");
  const ecrit = input.trim().length > 0 && input !== restaure;

  // Chantier Laya : pendant la frappe, pré-charger le modèle du rôle
  // probable. Rien sur un choix manuel de modèle ; le backend refuse seul
  // quand un run tient des ressources. Aucun outil n'est choisi ici.
  useEffect(() => {
    if (streaming || selection.role || !ecrit || input.trim().length < 12) return;
    const minuteur = setTimeout(() => {
      void conversationClient.prechauffer(input).catch(() => {});
    }, 900);
    return () => clearTimeout(minuteur);
  }, [input, ecrit, streaming, selection.role]);
  // L'agent s'ouvre quand la conversation s'affiche, le modèle à la première lettre : 14 s et 60 s que « Bonjour »
  // attendait (mesuré le 2026-12-23) passent pendant que l'opérateur lit et écrit.
  useEffect(() => {
    if (!sessionId || !filPret) return;
    const minuteur = setTimeout(() => { void conversationClient.preparer(sessionId).catch(() => {}); }, 400);
    return () => clearTimeout(minuteur);
  }, [sessionId, filPret]);
  const projetLieRef = useRef<string | null>(null);
  projetLieRef.current = useProjetLie(sessionId).projetId;
  const inputRef = useRef("");
  inputRef.current = input;
  useEffect(() => { useBrouillons.getState().charger(); }, []);
  useEffect(() => {
    if (!sessionId || !filPret) return;
    const minuteur = setTimeout(() => useBrouillons.getState().garder(sessionId, input), 400);
    return () => clearTimeout(minuteur);
  }, [sessionId, filPret, input]);
  useEffect(() => {
    if (!sessionId || !ecrit || streaming) return;
    void conversationClient.preparer(sessionId, { modele: true, role: selection.role || undefined }).catch(() => {});
  }, [sessionId, ecrit, streaming, selection.role]);
  const stopRef = useRef<() => void>(() => {});
  const suiteRef = useRef<(s: Suite) => void>(() => {});
  const commandeRef = useRef<(c: CommandeControle, source: "voix" | "texte") => void>(() => {});
  // Le tour dont la voix rend compte : la lecture audio arrive après la fin
  // du flux, et ses mesures doivent rejoindre le bon message.
  const tourVocalRef = useRef<string>("");
  const noterRef = useRef<(id: string, genre: GenreEtape, libelle: string, m?: Partial<MesuresTour>) => void>(() => {});
  const envoyerDit = useCallback((t: string, mesure?: MesureTranscription) => sendRef.current(t, mesure), []);
  // Une prise de parole coupe le tour — sauf quand une action attend un
  // accord : l'opérateur parle alors pour dire « autorise » ou « refuse »,
  // et arrêter le tour refuserait l'action avant qu'il ait fini sa phrase.
  const accordEnAttenteRef = useRef(false);
  const interrompreDit = useCallback(() => {
    if (accordEnAttenteRef.current) voixRef.current.vocale.taire();
    else stopRef.current();
  }, []);
  const voix = useVoixAssistant({
    envoyer: envoyerDit, interrompre: interrompreDit, streaming,
    onCommande: (c) => commandeRef.current(c, "voix"),
    onPremierAudio: () => {
      if (tourVocalRef.current) noterRef.current(tourVocalRef.current, "audio", "premier son", { premierAudioA: performance.now() });
    },
    onFinLecture: (coupee) => {
      if (tourVocalRef.current) noterRef.current(tourVocalRef.current, coupee ? "interruption" : "fin_audio",
        coupee ? "voix coupée" : "fin de la lecture", { finAudioA: performance.now(), ...(coupee ? { interrompu: true } : {}) });
    },
  });
  // Lue par `send` au moment du tour : en dépendance, elle recréerait
  // `send` à chaque rendu.
  const voixRef = useRef(voix);
  voixRef.current = voix;


  const {
    data: modelRolesData, isError: rolesFailed, refetch: refetchRoles,
  } = useSystemModelRoles();
  const joindre = useCallback((files: File[]) => {
    const noms = files.map((f) => f.name);
    setLecture((l) => [...l, ...noms]);
    void lireFichiers(files, sessionId, setError)
      .then((lus) => setAttachments((prev) => [...prev, ...lus]))
      .finally(() => setLecture((l) => l.filter((n) => !noms.includes(n))));
  }, [sessionId]);

  const models = useMemo(() => modelRolesData?.models ?? [], [modelRolesData]);
  // §9.4 : les modèles cloud et, pour un service fermé, pourquoi. Le
  // catalogue public d'OpenRouter est mis en cache côté serveur (10 min).
  const { data: cloudData } = useQuery({
    queryKey: ["modeles-cloud"], queryFn: clesClient.modelesCloud, staleTime: 60_000,
  });

  // `X-Hermes-Thinking` est une décision prise *avant* le tour ; par Hermes
  // Agent, le raisonnement suit la config de l'agent et l'en-tête dit
  // toujours « false ». Mesuré le 2026-09-30 : six modèles sur six
  // émettaient un raisonnement que le panneau déclarait « désactivé ». Le
  // raisonnement effectivement reçu fait donc foi.
  const lastRouting = useMemo(() => {
    const dernier = [...messages].reverse().find((m) => m.routing);
    if (!dernier?.routing) return undefined;
    return dernier.thinking && !dernier.routing.thinking
      ? { ...dernier.routing, thinking: true }
      : dernier.routing;
  }, [messages]);
  const lastContext = useMemo(
    () => [...messages].reverse().find((m) => m.context)?.context,
    [messages],
  );
  accordEnAttenteRef.current = messages.some((m) => m.approvals?.some((a) => a.etat === "attente"));
  /** La jauge de contexte : le tour vivant d'abord (mesure du runtime ou
   *  estimation étiquetée), sinon les mesures finales du dernier tour,
   *  sinon l'ancien champ `context` des tours d'avant les métriques —
   *  jamais une valeur inventée quand rien n'est connu. */
  const jauge = useMemo(() => {
    const [dernier, precedent] = messages.filter((m) => m.role === "assistant" && (m.metriquesVives || m.metriques || m.context)).slice(-2).reverse();
    if (!dernier) return { courant: null, pic: null, fenetre: null, enDirect: false, seuil: null };
    const avant = precedent?.metriques?.contexte ?? null;
    if (dernier.statutTour === "en_cours" && dernier.metriquesVives) {
      return { courant: dernier.metriquesVives.contexte, avant, pic: null,
        fenetre: dernier.metriquesVives.fenetre ?? null, enDirect: true,
        seuil: dernier.metriquesVives.seuil_compaction ?? null };
    }
    if (dernier.metriques) {
      return { courant: dernier.metriques.contexte, avant, pic: dernier.metriques.contexte_pic ?? null,
        fenetre: dernier.metriques.fenetre ?? dernier.context?.window ?? null, enDirect: false,
        seuil: dernier.metriques.seuil_compaction ?? null };
    }
    const c = dernier.context;
    if (!c) return { courant: null, pic: null, fenetre: null, enDirect: false, seuil: null };
    return { seuil: null,
      courant: c.used_tokens_mesure
        ? { valeur: c.used_tokens_mesure, nature: "mesuree" as const, source: "llama-server, dernier appel" }
        : { valeur: c.used_tokens_estimate, nature: "estimee" as const, source: "caractères / 4" },
      pic: null, fenetre: c.window || null, enDirect: false,
    };
  }, [messages]);
  const dernierInspection = useMemo(
    () => [...messages].reverse().find((m) => m.inspection)?.inspection,
    [messages],
  );
  // Une conversation rouverte n'a pas encore d'événement « done » : son
  // état de résumé est relu à l'ouverture, puis chaque tour le remplace.
  const [resumeOuverture, setResumeOuverture] = useState<ResumeEtat | undefined>();
  useEffect(() => {
    setResumeOuverture(undefined);
    if (!sessionId) return;
    let annule = false;
    conversationClient.context(sessionId)
      .then((r) => { if (!annule) setResumeOuverture(r.resume); })
      .catch(() => { /* le prochain tour rapportera l'état */ });
    return () => { annule = true; };
  }, [sessionId]);
  const lastResume = useMemo(
    () => [...messages].reverse().find((m) => m.resume)?.resume ?? resumeOuverture,
    [messages, resumeOuverture],
  );
  const agentSkills = useAgentSkills();
  const skillCommands = useMemo(() => skillsToSlashCommands(agentSkills.data), [agentSkills.data]);
  // HOS-138 bis : les commandes que l'agent annonce lui-meme (/model,
  // /tools, /reset, ...) au-dela de /compact deja cablee statiquement.
  // Vide tant qu'aucune session ACP n'est ouverte (avant le premier
  // message) -- jamais une erreur, le menu se contente d'etre plus court.
  const agentCommandsQuery = useConversationCommands(sessionId);
  const agentCommands = useMemo(
    () => agentCommandsToSlashCommands(agentCommandsQuery.data?.commands),
    [agentCommandsQuery.data]);
  // Le plan de contrôle au clavier, en tête : `/stop` tapé est exécuté
  // par l'interface (`send` le reconnaît avant tout envoi), jamais par
  // l'agent — même s'il annonce une commande du même nom.
  const extraCommands = useMemo(() => {
    const controle = new Set(COMMANDES_SLASH.map((c) => c.cmd));
    return [
      ...COMMANDES_SLASH.map((c) => ({
        cmd: c.cmd, label: c.cmd, description: c.description, icon: Mic, implemented: true, insertText: c.cmd,
      })),
      ...skillCommands, ...agentCommands.filter((c) => !controle.has(c.cmd)),
    ];
  }, [skillCommands, agentCommands]);

  /* ── Session lifecycle ─────────────────────────────────────────── */

  const loadHistory = useCallback(async (id: string) => {
    try {
      const data = await conversationClient.session(id);
      const raw = (data as { messages?: {
        role: string; content: string; timestamp: string; index?: number; provenance?: Provenance;
      }[] }).messages ?? [];
      if (raw.length === 0) return false;
      // Les avis déjà donnés : sans cette relecture, le pouce disparaissait
      // au rechargement alors que le serveur l'avait enregistré.
      const avis = await conversationClient.avisDe(id).then((r) => r.avis).catch(() => ({} as Record<string, number>));
      // Les métriques de chaque tour, persistées côté backend : l'inspecteur
      // d'une réponse les relit après rechargement au lieu de les perdre.
      const tours = await conversationClient.tours(id).catch(() => null);
      const parIndex = new Map((tours?.tours ?? [])
        .filter((t) => t.message_index !== null)
        .map((t) => [t.message_index as number, t]));
      setMessages(raw.map((m) => {
        const note = m.index !== undefined ? avis[String(m.index)] : undefined;
        const tour = m.index !== undefined ? parIndex.get(m.index) : undefined;
        return {
          id: uid(),
          role: m.role === "user" ? "user" : "assistant",
          content: m.content,
          timestamp: m.timestamp,
          ...(m.index !== undefined ? { messageIndex: m.index } : {}),
          ...(m.provenance ? { provenance: m.provenance } : {}),
          ...(m.provenance?.fichiers?.length ? { fichiers: m.provenance.fichiers } : {}),
          ...(m.provenance?.livraison ? { livraison: m.provenance.livraison } : {}),
          ...(m.provenance?.cartes ? { cartes: m.provenance.cartes } : {}),
          ...(m.provenance?.souvenirs ? { souvenirs: m.provenance.souvenirs } : {}),
          ...(m.provenance?.sans_outil ? { sansOutil: m.provenance.sans_outil } : {}),
          ...(m.provenance?.echec_tu ? { echecTu: m.provenance.echec_tu } : {}),
          ...(m.provenance?.references ? { references: m.provenance.references } : {}),
          ...(m.provenance?.debut_final ? { debutFinal: m.provenance.debut_final } : {}),
          ...(m.provenance?.plan ? { plan: m.provenance.plan } : {}),
          ...(m.provenance?.consignes?.length ? { consignes: m.provenance.consignes } : {}),
          ...(m.provenance?.questions?.length ? { questions: m.provenance.questions.map((q) => ({ ...q, choix: [], etat: q.issue })) } : {}),
          ...(note === 1 || note === -1 ? { avisInitial: note } : {}),
          ...(tour ? { tourId: tour.tour_id, statutTour: tour.statut, raisonFin: tour.raison_fin,
            metriques: (tour.metriques as MetriquesFinales | null) ?? null } : {}),
        };
      }));
      return true;
    } catch {
      return false;
    }
  }, []);

  /** Revenir sur une conversation qui génère encore : le tour vit côté
   *  backend (`tours.py`), on s'y rattache depuis son début — le message
   *  en cours n'est pas encore dans l'historique, il se reconstruit du
   *  flux, sans doublon. Ne relance rien. */
  const rattacher = useCallback(async (id: string) => {
    const r = await conversationClient.tours(id).catch(() => null);
    const actif = r?.actif;
    if (!actif || actif.statut !== "en_cours") return;
    const assistantId = uid();
    setMessages((prev) => [...prev, {
      id: assistantId, role: "assistant", content: "", timestamp: actif.debut ?? new Date().toISOString(),
      tourId: actif.tour_id, statutTour: "en_cours", etapes: [], mesures: { envoiA: performance.now() },
    }]);
    const controller = new AbortController();
    abortRef.current = controller;
    seqRef.current = 0;
    setStreaming(true);
    try {
      await reprendreTour(id, actif.tour_id, 0, gestionnairesRef.current(assistantId, false), controller.signal);
    } catch (e) {
      setError(e instanceof Error ? e.message : "reprise du tour impossible");
    } finally {
      if (abortRef.current === controller) {
        setStreaming(false);
        abortRef.current = null;
      }
    }
  }, []);

  // Tant que le fil n'est pas relu, il n'est pas vide : sinon la figure de l'accueil éclaire le retour au chat.

  // Restore the previous session across reloads: the history endpoint has
  // always existed and was simply never called, so every refresh silently
  // started a blank conversation over a session that still held its
  // transcript server-side.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      // Une adresse `#conversation/conv_…` (palette, téléphone, lien) l'emporte sur la dernière ouverte ici.
      const demandee = useCockpitStore.getState().activeViewParam;
      const stored = demandee?.startsWith("conv_") ? demandee : typeof window !== "undefined"
        ? window.localStorage.getItem(SESSION_STORAGE_KEY) : null;
      if (stored) {
        // Une conversation demandée s'ouvre même vide : la palette vient de la créer, liée à un projet ou avec un brouillon.
        const ok = await loadHistory(stored)
          || (stored === demandee && await conversationClient.session(stored).then((d) => d.success).catch(() => false));
        if (!cancelled && ok) {
          window.localStorage.setItem(SESSION_STORAGE_KEY, stored);
          setSessionId(stored); setFilPret(true); setInput(brouillonDe(stored)); setRestaure(brouillonDe(stored)); void rattacher(stored); return;
        }
      }
      try {
        const started = await conversationClient.start();
        if (cancelled) return;
        setSessionId(started.session_id);
        setFilPret(true);
        window.localStorage.setItem(SESSION_STORAGE_KEY, started.session_id);
      } catch {
        if (!cancelled) setError("Impossible d'ouvrir une session : Hermes OS est-il démarré ?");
      }
    })();
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadHistory]);

  /** Quitter une conversation éphémère l'efface ; un échec est rattrapé par l'oubli à deux heures du backend. */
  const oublierSiEphemere = useCallback((id: string) => {
    if (estEphemere(id)) void conversationClient.remove(id).catch(() => {});
  }, []);

  const newConversation = useCallback(async (ephemere = false) => {
    abortRef.current?.abort();
    setStreaming(false);
    setError(null);
    // Une conversation encore vide est déjà « nouvelle » ; avec un brouillon, elle en est une autre.
    if (sessionId && messages.length === 0 && !inputRef.current.trim() && ephemere === estEphemere(sessionId)) { textareaRef.current?.focus(); return; }
    const texte = messages.length === 0 ? inputRef.current : "";
    // Un texte tapé avant de passer en éphémère y suit l'opérateur, au lieu de rester en brouillon dans l'autre.
    useBrouillons.getState().garder(sessionId, ephemere || estEphemere(sessionId) ? "" : inputRef.current);
    try {
      const started = await conversationClient.start(undefined, ephemere);
      oublierSiEphemere(sessionId);
      // La suite d'un travail se fait dans le même projet : à délier d'un clic si ce n'est pas le cas.
      if (projetLieRef.current) await conversationClient.bindProject(started.session_id, projetLieRef.current);
      setSessionId(started.session_id);
      window.localStorage.setItem(SESSION_STORAGE_KEY, started.session_id);
      setMessages([]);
      setInput(ephemere ? texte : "");
      textareaRef.current?.focus();
    } catch {
      setError("Impossible d'ouvrir une nouvelle session.");
    }
  }, [sessionId, messages.length, oublierSiEphemere]);

  const switchSession = useCallback(async (id: string) => {
    setSessionPickerOpen(false);
    if (id === sessionId) return;
    useBrouillons.getState().garder(sessionId, inputRef.current);
    // Se détacher du flux, jamais annuler : le tour de la conversation
    // quittée continue côté backend, et on s'y rattachera au retour.
    abortRef.current?.abort();
    setStreaming(false);
    setError(null);
    oublierSiEphemere(sessionId);
    const ok = await loadHistory(id);
    setSessionId(id);
    setInput(brouillonDe(id));
    setRestaure(brouillonDe(id));
    window.localStorage.setItem(SESSION_STORAGE_KEY, id);
    if (!ok) setMessages([]);
    void rattacher(id);
  }, [sessionId, loadHistory, rattacher, oublierSiEphemere]);

  /** Une nouvelle conversation depuis un message ; l'originale reste telle quelle. */
  const brancher = useCallback(async (garder: number, aEnvoyer?: string) => {
    if (!sessionId) return;
    try {
      const branche = await conversationClient.brancher(sessionId, garder);
      await switchSession(branche.session_id);
      if (aEnvoyer) setFileAttente([{ id: uid(), texte: aEnvoyer }]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [sessionId, switchSession]);

  const modifierMessage = useCallback(async (garder: number, texte: string, point?: string) => {
    if (!sessionId) return;
    try {
      if (point) await conversationClient.revenir(sessionId, point);
      await brancher(garder, texte);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [sessionId, brancher]);

  const runSlashCommand = useCallback((command: SlashCommand) => {
    // Une commande de contrôle choisie au menu s'exécute : la réinsérer
    // dans le composeur rouvrait le menu, et Entrée la choisissait encore
    // — `/muet` ne partait jamais (vu au navigateur le 2026-10-08).
    const controle = reconnaitreSlash(command.cmd);
    if (controle) {
      setInput("");
      commandeRef.current(controle, "texte");
      return;
    }
    // Une compétence de l'agent (`insertText`) n'est pas une action locale
    // comme les 5 commandes ci-dessous : il n'y a rien à ouvrir côté
    // Cockpit, c'est un message pour l'agent. On la laisse dans le
    // composeur, complétée par l'opérateur, envoyée normalement.
    // Rien à compléter (`/document`, `/relire`) : le menu l'exécute, au lieu de réécrire ce qui est déjà tapé.
    const suite = lireSuite(command.cmd);
    if (suite && suite.genre !== "aide" && suite.genre !== "corrige") {
      setInput("");
      suiteRef.current(suite);
      return;
    }
    if (command.insertText !== undefined) {
      setInput(command.insertText);
      return;
    }
    setInput("");
    if (command.cmd === "/clean") {
      void newConversation();
    } else if (command.cmd === "/resume") {
      setSessionPickerOpen(true);
    } else if (command.cmd === "/context") {
      setContextPanelOpen(true);
    } else if (command.cmd === "/help") {
      setHelpOpen(true);
    }
    // `/compact` a maintenant `insertText` (HOS-138 bis) : intercepté par
    // la branche `insertText !== undefined` plus haut, jamais ici.
  }, [newConversation]);

  /* ── Scrolling ─────────────────────────────────────────────────── */

  const onScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    pinnedRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  }, []);

  useEffect(() => {
    // `scrollIntoView` bubbles to every scrollable ancestor, not just this
    // transcript — on a short viewport (a maximized/ultrawide window) it
    // also scrolled the outer page container, pushing this Center's own
    // header behind the fixed instrument bar (measured: header top at
    // y=-7, fully hidden). Scrolling the transcript's own element directly
    // never touches an ancestor.
    if (!pinnedRef.current) return;
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: streaming ? "auto" : "smooth" });
  }, [messages, streaming]);

  /* ── Sending ───────────────────────────────────────────────────── */

  /** Note une étape du déroulé d'un tour, et ses mesures éventuelles. */
  const noter = useCallback((id: string, genre: GenreEtape, libelle: string, m?: Partial<MesuresTour>) => {
    const t = performance.now();
    setMessages((prev) => prev.map((msg) => (msg.id !== id ? msg : {
      ...msg,
      etapes: [...(msg.etapes ?? []), { t, genre, libelle }],
      ...(m ? { mesures: { ...(msg.mesures ?? { envoiA: t }), ...m } } : {}),
    })));
  }, []);
  noterRef.current = noter;

  /** Ce que le flux d'un tour fait à son message — le même pour un envoi
   *  et pour une reprise (`reprendreTour`) : la seconde ne doit rien
   *  afficher que la première n'aurait affiché. */
  const gestionnaires = useCallback((assistantId: string, parler: boolean): StreamHandlers => {
    const vocale = voixRef.current.vocale;
    const patch = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));
    return {
      onRouting: (routing) => {
        activer("routage", routing.model || "");
        patch((m) => ({ ...m, routing }));
        noter(assistantId, "routage",
          `routage : ${routing.model || "?"} · ${routing.runtime ? "Hermes Agent" : "direct"}${routing.taskType ? ` · ${routing.taskType}` : ""}`);
      },
      onReroute: (r) => {
        activer("routage", r.model || "");
        patch((m) => (m.routing ? { ...m, routing: { ...m.routing, ...r } } : m));
        noter(assistantId, "routage", `routage : ${r.model || "?"} — ${r.reason}`);
      },
      onEtape: (texte, attente) => {
        const modele = modeleDEtape(texte);
        activer("chargement", [modele && nomModele(modele), attente ? `réponse dans ${attente} s environ` : ""].filter(Boolean).join(" · "));
        noter(assistantId, "envoi", texte);
      },
      onAccesDossier: (acces) => patch((m) => ({ ...m, acces })),
      onQuestion: (q) => {
        signalerOperateur("alerte", "une question t'attend", 30000);
        activer("accord", "");
        patch((m) => ({ ...m, questions: [...(m.questions ?? []).filter((x) => x.id !== q.id), { ...q, etat: "attente" }] }));
        if (parler) vocale.annoncer(`${q.question} ${q.choix.length ? `Au choix : ${q.choix.join(", ")}.` : ""}`);
      },
      onQuestionFinie: (f) => {
        activer("raisonnement", "");
        patch((m) => ({ ...m, questions: (m.questions ?? []).map((x) => (x.id === f.id ? { ...x, etat: f.issue, reponse: f.reponse } : x)) }));
      },
      onConsigne: (texte) => patch((m) => ({ ...m, consignes: [...(m.consignes ?? []), texte] })),
      onBoucle: (b) => (activer("boucle", b.outils.join(" / ")), noter(assistantId, "erreur",
        `boucle d'outils repérée : ${b.outils.join("/")} × ${b.nombre} (${b.motif.replace(/_/g, " ")}) — signal seulement, le tour continue`)),
      onFirstChunk: () => noter(assistantId, "premier_jeton", "premier jeton", { premierJetonA: performance.now() }),
      onThinking: (t) => {
        signalerOperateur("reflexion", "raisonnement en cours", 6000);
        activerSiLibre("raisonnement");
        patch((m) => ({ ...m, thinking: (m.thinking ?? "") + t }));
      },
      onContent: (t) => {
        signalerOperateur("ecriture", REPONSE_EN_COURS, 6000);
        activerSiLibre("redaction");
        if (parler) vocale.dire(t);
        patch((m) => ({ ...m, content: m.content + t }));
      },
      onToolCall: (calls) => {
        // Le nom de l'outil dit la posture mieux que n'importe quel
        // événement : `workspace_read` est une lecture, point.
        const nom = calls.find((c) => c.function?.name)?.function?.name ?? "";
        if (nom) signalerOperateur(postureDOutil(nom), nom, 10000);
        const appel = calls.find((c) => c.function?.name);
        if (appel?.function) activer(activiteDOutil(appel.function.name),
          detailDOutil(appel.function.name, appel.function.arguments as Record<string, unknown> | undefined));
        for (const c of calls) if (c.function?.name) noter(assistantId, "outil", `outil : ${c.function.name}`);
        return patch((m) => {
        const searchAdditions = calls
          .filter((c) => c.function?.name === "web_search")
          .map((c) => ({ query: String(c.function?.arguments?.query ?? "") }));
        const toolAdditions = calls
          .filter((c) => c.function?.name && c.function.name !== "web_search")
          .map((c) => ({
            name: c.function!.name,
            arguments: c.function!.arguments ?? {},
          }));
        let next: ChatMessage = { ...m, debutFinal: m.content.length };
        if (searchAdditions.length) {
          next = { ...next, searches: [...(next.searches ?? []), ...searchAdditions] };
        }
        if (toolAdditions.length) {
          next = { ...next, toolCalls: [...(next.toolCalls ?? []), ...toolAdditions] };
        }
        return next;
        });
      },
      onToolResult: (results) => {
        for (const r of results) noter(assistantId, "resultat", `résultat : ${r.name}`);
        // Le résultat rendu, le modèle le lit : c'est de nouveau lui qui travaille.
        activerSiLibre("raisonnement");
        patch((m) => {
        let next = m;
        if (next.searches?.length) {
          const searches = [...next.searches];
          for (const r of results) {
            const idx = searches.findIndex((s) => s.result === undefined);
            if (idx >= 0) searches[idx] = { ...searches[idx], result: r.result };
          }
          next = { ...next, searches };
        }
        if (next.toolCalls?.length) {
          const toolCalls = [...next.toolCalls];
          for (const r of results) {
            const idx = toolCalls.findIndex(
              (t) => t.result === undefined && t.name === r.name,
            );
            if (idx >= 0) toolCalls[idx] = { ...toolCalls[idx], result: r.result };
          }
          next = { ...next, toolCalls };
        }
        return next;
        });
      },
      onApprovalRequired: (accord) => {
        signalerOperateur("alerte", "autorisation demandée", 30000);
        activer("accord", (accord.cible || "").split(/[\\/]/).pop() ?? "");
        noter(assistantId, "aegis", `Aegis suspend : ${accord.action || accord.action_type} ${accord.cible}`);
        patch((m) => ({
          ...m,
          approvals: [...(m.approvals ?? []).filter((a) => a.approval_id !== accord.approval_id),
            { ...accord, etat: "attente" }],
        }));
        // La confirmation vocale : l'action est nommée, et seule cette
        // demande-là peut être tranchée à la voix (`executerCommande`).
        if (parler) {
          const cible = accord.cible ? ` pour ${accord.cible.split(/[\\/]/).pop()}` : "";
          vocale.annoncer(`Hermes demande ton accord : ${accord.action || accord.action_type}${cible}. Dis autorise ou refuse.`);
        }
      },
      onApprovalResolved: (issue) => {
        activer(issue.issue === "approved" ? "accorde" : "refuse", "",
          { a: "raisonnement", ms: 1400 });
        noter(assistantId, "aegis_fin",
          issue.issue === "approved" ? "accordée : l'action reprend"
            : issue.issue === "refused" ? "refusée" : `sans décision (${issue.detail})`);
        patch((m) => ({
          ...m,
          approvals: (m.approvals ?? []).map((a) => (a.approval_id !== issue.approval_id ? a : {
            ...a,
            etat: issue.issue === "approved" ? "approved" : issue.issue === "refused" ? "refused" : "expired",
            detail: issue.detail,
          })),
        }));
      },
      onDone: (payload) => {
        patch((m) => ({ ...m, context: payload.context, resume: payload.resume,
          messageIndex: payload.messageIndex, inspection: payload.inspection,
          ...(payload.metriques ? { metriques: payload.metriques } : {}),
          ...(payload.fichiers?.length ? { fichiers: payload.fichiers } : {}),
          ...(payload.livraison ? { livraison: payload.livraison } : {}),
          ...(payload.souvenirs ? { souvenirs: payload.souvenirs } : {}),
          ...(payload.sansOutil ? { sansOutil: payload.sansOutil } : {}),
          ...(payload.echecTu ? { echecTu: payload.echecTu } : {}),
          ...(payload.references ? { references: payload.references } : {}),
          ...(payload.plan ? { plan: payload.plan } : {}) }));
        for (const f of payload.fichiers ?? []) {
          if (f.existe === false) noter(assistantId, "erreur", `annoncé mais absent du disque : ${f.chemin}`);
        }
        noter(assistantId, "fin_reponse", "réponse terminée", { finReponseA: performance.now() });
        activer("repos");
        // Le premier tour est ce qui ouvre la session ACP -- avant
        // ca, `/commands` rend toujours []. Sans ce refetch, le menu
        // resterait vide jusqu'au prochain montage ou focus de la
        // fenetre, alors que l'agent vient tout juste d'annoncer les
        // siennes (HOS-138 bis).
        void agentCommandsQuery.refetch();
      },
      onError: (message) => {
        noter(assistantId, "erreur", `erreur : ${message.slice(0, 120)}`);
        patch((m) => ({ ...m, error: message }));
        activer("erreur", "", { a: "repos", ms: 6000 });
      },
      onPlan: (plan) => patch((m) => ({ ...m, plan })),
      onTour: (tour) => patch((m) => ({ ...m, tourId: tour.tour_id, statutTour: tour.statut })),
      onSeq: (seq) => { seqRef.current = seq; },
      onMetriques: (mv) => patch((m) => ({ ...m, metriquesVives: mv })),
      onTourFin: (finTour) => {
        setVersionListe((v) => v + 1);
        patch((m) => ({
          ...m, statutTour: finTour.statut, raisonFin: finTour.raison,
          ...(finTour.metriques ? { metriques: finTour.metriques } : {}),
          ...(finTour.message_index !== null && m.messageIndex === undefined ? { messageIndex: finTour.message_index } : {}),
        }));
      },
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [noter, activer, activerSiLibre, signalerOperateur]);
  gestionnairesRef.current = gestionnaires;

  const dernierPlan = useMemo(() => [...messages].reverse().find((m) => m.plan)?.plan ?? null, [messages]);

  /** Le prochain envoi, et lui seul, part comme un contrôle de sécurité. */
  const auditRef = useRef(false);
  const envoyerRef = useRef<(t: string) => Promise<void>>(async () => {});
  const send = useCallback(async (text: string, mesure?: MesureTranscription, reprise?: { role?: string }) => {
    // `/compact` n'est pas une commande de l'agent : envoyé tel quel, le
    // modèle *rédigeait* un « rapport de compaction » sans qu'aucune
    // compaction n'ait lieu (2026-10-14). La commande réelle est `/compress`.
    const trimmed = text.trim().replace(/^\/compact\b/, "/compress");
    // Le plan de contrôle au clavier (`/stop`, `/autorise`…) : exécuté par
    // l'interface, jamais envoyé au modèle — et utilisable pendant un tour.
    const commande = reconnaitreSlash(trimmed);
    if (commande) {
      setInput("");
      commandeRef.current(commande, "texte");
      return;
    }
    const suite = lireSuite(trimmed);
    if (suite && sessionId) {
      setInput("");
      suiteRef.current(suite);
      return;
    }
    const audit = auditRef.current;
    auditRef.current = false;
    if ((!trimmed && attachments.length === 0) || streaming || !sessionId) return;

    // Lot 3 : détecter une mission *avant* de générer. Borné à 800 ms ; une
    // panne ou un délai envoie au chat comme avant — jamais de blocage. Pas
    // pour un tour dit (la voix attend une réponse, pas une question).
    let suggestion = false;
    if (sansDetectionRef.current) {
      sansDetectionRef.current = false;
    } else if (!mesure && !reprise && trimmed.length >= 40) {
      const ctrl = new AbortController();
      const minuteur = window.setTimeout(() => ctrl.abort(), 800);
      const det = await conversationClient.detectionMission(trimmed, ctrl.signal).catch(() => null);
      window.clearTimeout(minuteur);
      if (det?.verdict === "mission") {
        setPropositionMission({ texte: trimmed, raisons: det.raisons, confiance: det.confiance });
        return;
      }
      suggestion = det?.verdict === "ambigu";
    }
    setPropositionMission(null);

    const pendingAttachments = attachments;
    let wireMessage = buildAttachmentPreamble(pendingAttachments) + trimmed;
    const images = pendingAttachments.filter((a) => a.image);

    const userMsg: ChatMessage = {
      id: uid(), role: "user", content: trimmed || "(pièce jointe sans message)",
      attachments: pendingAttachments.length ? pendingAttachments : undefined,
      timestamp: new Date().toISOString(),
      ...(suggestion ? { suggestionMission: true } : {}),
    };
    const assistantId = uid();
    const envoiA = performance.now();
    // Le déroulé commence à la fin de parole quand le tour a été dit : c'est
    // là que l'attente de l'opérateur commence, pas à l'envoi.
    const etapes: EtapeTour[] = mesure ? [
      { t: mesure.finParoleA, genre: "parole", libelle: "fin de parole" },
      { t: envoiA, genre: "transcription", libelle: `transcription reçue (${mesure.attenteMs} ms${mesure.whisperMs !== undefined ? `, Whisper ${mesure.whisperMs} ms` : ""})` },
    ] : [];
    etapes.push({ t: envoiA, genre: "envoi", libelle: mesure ? "envoyé au modèle (voix)" : "envoyé au modèle" });
    // Une reprise remplace l'essai raté : la question ne s'affiche ni ne s'enregistre deux fois.
    const garder = (prev: ChatMessage[]) => (reprise ? prev.slice(0, prev.findLastIndex((m) => m.role === "user")) : prev);
    const choix: ModelSelection = reprise?.role !== undefined ? { role: reprise.role } : selection;
    if (reprise?.role !== undefined) setSelection(choix);
    setMessages((prev) => [...garder(prev), userMsg, {
      id: assistantId, role: "assistant", content: "",
      timestamp: new Date().toISOString(),
      etapes,
      mesures: {
        envoiA,
        ...(mesure ? { finParoleA: mesure.finParoleA, attenteTranscriptionMs: mesure.attenteMs, whisperMs: mesure.whisperMs } : {}),
      },
    }]);
    setInput("");
    setAttachments([]);
    setError(null);
    setStreaming(true);
    activer(images.length ? "vision" : /^\/(compact|compress)\b/.test(trimmed) ? "compactage" : "chargement",
      images.length ? `${images.length} image(s)` : "");
    pinnedRef.current = true;
    // L'opérateur n'a pas à attendre le bus pour savoir : le flux est
    // ouvert maintenant, et `chat.token` n'arrivera qu'après. La tenue
    // est courte et renouvelée à chaque signal, si bien qu'un flux
    // interrompu sans prévenir rend la main de lui-même.
    signalerOperateur("reflexion", "flux ouvert", 8000);

    const controller = new AbortController();
    abortRef.current = controller;
    // Voice 2.0 : un tour dit est lu pendant qu'il s'écrit, phrase par
    // phrase — la première s'entend avant que la réponse soit finie.
    const vocale = voixRef.current.vocale;
    const parler = voixRef.current.reponseParlee();
    vocale.taire();
    tourVocalRef.current = parler ? assistantId : "";

    const patch = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? fn(m) : m)));

    // Chantier Laya : une commande système reconnue devient une offre à
    // côté de la réponse — le tour part vers le modèle comme avant.
    if (trimmed) {
      void conversationClient.proposerAction(trimmed)
        .then((r) => { if (r.proposition) patch((m) => ({ ...m, proposition: r.proposition! })); })
        .catch(() => {});
    }

    try {
      if (images.length) {
        // Hermes Eyes d'abord : le chargement du modèle vision et l'attente
        // de la carte se voient dans le déroulé, au lieu d'un silence.
        noter(assistantId, "outil", `Hermes Eyes décrit ${images.length} image(s)…`);
        const r = await conversationClient.joindreImages(sessionId,
          images.map((i) => ({ nom: i.name, donnees_b64: i.content })), trimmed);
        if (!r.success) throw new Error(`Images non jointes : ${r.error ?? "erreur inconnue"}`);
        wireMessage = (r.annexe ?? "") + wireMessage;
        const decrites = (r.images ?? []).filter((i) => i.description).length;
        noter(assistantId, "resultat", `${decrites}/${r.images?.length ?? 0} image(s) décrite(s), déposées dans ${(r.images ?? []).map((i) => i.chemin).join(", ")}`);
      }
      await streamConversation(
        {
          sessionId, message: wireMessage, signal: controller.signal,
          ...(choix.role ? { role: choix.role } : {}),
          ...(choix.thinking !== undefined ? { thinking: choix.thinking } : {}),
          ...(choix.reasoningEffort ? { reasoningEffort: choix.reasoningEffort } : {}),
          ...(choix.reasoningBudgetTokens !== undefined
            ? { reasoningBudgetTokens: choix.reasoningBudgetTokens } : {}),
          ...(choix.direct ? { direct: true } : {}),
          ...(choix.cloud ? { modeleCloud: choix.cloud } : {}),
          ...(reprise ? { reessayer: true } : {}),
          ...(modePlanRef.current ? { plan: true } : {}),
          ...(audit ? { audit: true } : {}),
          ...(styleRef.current ? { style: styleRef.current } : {}),
        },
        gestionnaires(assistantId, parler),
      );
    } catch (e) {
      if (e instanceof TourOccupeError) {
        // Le backend a refusé avant d'enregistrer quoi que ce soit : le
        // message optimiste disparaît, et on suit le tour déjà en cours.
        setMessages((prev) => prev.filter((m) => m.id !== assistantId && m.id !== userMsg.id));
        setInput(text);
        setStreaming(false);
        abortRef.current = null;
        void rattacher(sessionId);
        return;
      }
      const message = e instanceof Error ? e.message : "Hermes est injoignable";
      patch((m) => ({ ...m, error: message }));
      noter(assistantId, "erreur", `erreur : ${message.slice(0, 120)}`);
      activer("erreur", "", { a: "repos", ms: 6000 });
      signalerOperateur("alerte", "flux interrompu", 8000);
      setError(message);
    } finally {
      if (controller.signal.aborted) {
        patch((m) => ({ ...m, interrupted: true }));
        noter(assistantId, "interruption", "tour interrompu", { interrompu: true, finReponseA: performance.now() });
        activer("interrompu", "", { a: "repos", ms: 2500 });
      } else if (parler) vocale.finDeReponse();
      // Rendre la main tout de suite plutôt que laisser la tenue expirer :
      // le flux est fini, l'affirmer six secondes de plus serait faux.
      tairelOperateur();
      // Une fin sans `done` ni erreur (flux coupé net) : l'orbe ne reste pas
      // figée sur la dernière activité vue.
      setActivite((cur) => (cur === "erreur" || cur === "interrompu" || cur === "repos" ? cur : "repos"));
      setStreaming(false);
      abortRef.current = null;
    }
  }, [sessionId, streaming, selection, attachments, signalerOperateur, tairelOperateur, noter, activer, gestionnaires, rattacher]);
  sendRef.current = (t: string, mesure?: MesureTranscription) => { void send(t, mesure); };

  useEffect(() => {
    if (streaming || filePause || fileAttente.length === 0) return;
    const [suivant, ...reste] = fileAttente;
    setFileAttente(reste);
    sansDetectionRef.current = true;
    sendRef.current(suivant.texte);
  }, [streaming, filePause, fileAttente]);

  /** Corriger l'agent en route : son tour s'arrête, ce message part aussitôt, le reste de la file suit. Ce qui est déjà
   *  écrit, à l'écran comme sur le disque, reste. */
  const corriger = useCallback(async (m: EnFile) => {
    // D'abord sans l'arrêter : l'agent sait recevoir une consigne entre deux outils.
    if (sessionId && (await conversationClient.orienter(sessionId, m.texte).catch(() => null))?.recue) {
      setFileAttente((f) => f.filter((x) => x.id !== m.id));
      return;
    }
    setFilePause(true);
    setFileAttente((f) => [m, ...f.filter((x) => x.id !== m.id)]);
    abortRef.current?.abort();
    voixRef.current.vocale.taire();
    try {
      // Le serveur ne rend la main qu'une fois le tour clos : envoyer avant ferait refuser le message (409).
      if (sessionId) await conversationClient.cancel(sessionId);
    } catch {
      // Un refus laisse le tour finir ; le message partira derrière.
    } finally {
      setFilePause(false);
    }
  }, [sessionId]);

  /** Arrête la réponse — modèle **et** voix, en une seule opération.
   *
   *  `abort()` seul ne coupait que le `fetch` : le navigateur cessait de
   *  lire, et l'agent continuait d'écrire. `conversationClient.cancel`
   *  atteint le tour ACP vivant par le mécanisme natif de l'agent (G-24 :
   *  même demande, 217 s sans annulation, 17 s avec) et libère une action
   *  qui attendait un accord. Et la voix : jusqu'au 2026-10-08, Stop
   *  laissait les phrases déjà synthétisées se lire jusqu'au bout. Le
   *  bouton Stop, Échap, « stop » dit ou tapé et la reprise de parole
   *  passent tous par ici. */
  const stop = useCallback(() => {
    setFileAttente([]);
    abortRef.current?.abort();
    voixRef.current.vocale.taire();
    if (sessionId) {
      void conversationClient.cancel(sessionId).catch(() => {
        // Le tour continue peut-etre cote agent : ne rien affirmer.
      });
    }
  }, [sessionId]);
  stopRef.current = stop;

  /** Accorder ou refuser une action suspendue — par la file d'Aegis. La
   *  porte qui attendait côté serveur relance l'action ; ce clic ne fait
   *  qu'enregistrer la décision. */
  const decider = useCallback((approvalId: string, approuve: boolean, racineDeProjet?: string, toujours?: boolean) => {
    const marquer = (etat: AccordEntry["etat"], detail?: string) => setMessages((prev) => prev.map((m) => (
      !m.approvals?.some((a) => a.approval_id === approvalId) ? m : {
        ...m, approvals: m.approvals.map((a) => (a.approval_id !== approvalId ? a : { ...a, etat, ...(detail ? { detail } : {}) })),
      })));
    marquer("envoi");
    (approuve ? governanceClient.approve(approvalId, racineDeProjet, toujours) : governanceClient.reject(approvalId))
      .then(() => {
        // Le flux confirmera la reprise (`approval_resolved`) ; si le tour
        // est déjà fermé, la décision enregistrée reste la vérité.
        if (!abortRef.current) marquer(approuve ? "approved" : "refused", "décision enregistrée");
      })
      .catch((e) => {
        marquer("attente");
        setNotice(`Décision non enregistrée : ${e instanceof Error ? e.message : String(e)}`);
      });
  }, []);

  /** Répondre à l'agent qui attend. Sans question ouverte, faux : le texte suit son chemin habituel. */
  const repondre = useCallback((id: string, reponse: string | string[] | null) => {
    const marquer = (p: Partial<QuestionEntry>) => setMessages((prev) => prev.map((m) => (
      !m.questions?.some((q) => q.id === id) ? m : { ...m, questions: m.questions.map((q) => (q.id === id ? { ...q, ...p } : q)) })));
    marquer({ etat: "envoi", erreur: undefined });
    conversationClient.repondre(sessionId, id, reponse)
      .catch((e) => marquer({ etat: "attente", erreur: e instanceof Error ? e.message : String(e) }));
  }, [sessionId]);
  const questionOuverte = streaming ? messages.flatMap((m) => m.questions ?? []).find((q) => q.etat === "attente") : undefined;

  const [aparte, setAparte] = useState<{ question: string; n: number } | null>(null);
  const [correction, setCorrection] = useState<string | null>(null);
  const [documentOuvert, setDocumentOuvert] = useState(false);
  const [volet, setVolet] = useState<"encours" | "pages" | null>(null);
  const clientRequetes = useQueryClient();
  /** Ce qui se passe à côté du fil : rien n'y est envoyé à l'agent de cette conversation. */
  const ouvrirSuite = useCallback((s: Suite) => {
    if (s.genre === "aide") setNotice(s.phrase);
    else if (s.genre === "aparte") setAparte((a) => ({ question: s.question, n: (a?.n ?? 0) + 1 }));
    else if (s.genre === "document") setDocumentOuvert(true);
    else if (s.genre === "encours" || s.genre === "pages") setVolet(s.genre);
    else if (s.genre === "securite") {
      if (!projetLieRef.current) setNotice("Lie d'abord un projet à cette conversation : c'est lui que je contrôle.");
      else { auditRef.current = true; sansDetectionRef.current = true; void envoyerRef.current("Contrôle la sécurité de ce projet, sans rien modifier."); }
    }
    else if (s.genre === "corrige") setCorrection(s.texte);
    else {
      void assistantClient.ouvrir({ ...s.travail, session_id: sessionId })
        .then(() => setNotice(DEPART[s.travail.genre]))
        .catch((e) => setError(raisonDuRefus(e)))
        .finally(() => void clientRequetes.invalidateQueries({ queryKey: ["assistant", "travaux"] }));
    }
  }, [sessionId, clientRequetes]);
  suiteRef.current = ouvrirSuite;
  envoyerRef.current = (t) => send(t);
  // Un tour que le backend a ouvert seul dans ce fil (un objectif, un passage répété) : l'écran s'y rattache, sans attendre un clic.
  const { data: travaux } = useTravaux(sessionId);
  const passage = travaux?.travaux.find((t) => t.statut === "en_cours" && t.fille === sessionId);
  const clePassage = passage ? `${passage.id}:${passage.essais ?? 0}` : "";
  const passageVu = useRef("");
  useEffect(() => {
    if (!clePassage || streaming || passageVu.current === clePassage) return;
    passageVu.current = clePassage;
    void loadHistory(sessionId).then(() => rattacher(sessionId));
  }, [clePassage, streaming, sessionId, loadHistory, rattacher]);
  const citerDansLaSaisie = useCallback((t: string) => {
    setInput((avant) => `${avant.trimEnd()}${avant.trim() ? "\n\n" : ""}${t}`);
    textareaRef.current?.focus();
  }, []);

  const [missionOuverte, setMissionOuverte] = useState<string | null>(null);
  const [fichierOuvert, setFichierOuvert] = useState<string | null>(null);
  /** Une ligne cliquée se cite dans le message ; plusieurs se citent à la suite. */
  const commenterLigne = useCallback((fichier: string, ligne: string) => {
    setFichierOuvert(null);
    setInput((t) => `${t.trimEnd()}${t.trim() ? "\n" : ""}${citation(fichier, ligne)}`);
    textareaRef.current?.focus();
  }, []);

  /** Le plan de contrôle : la voix et le clavier aboutissent ici, jamais au
   *  modèle (`commandes-controle.ts`). */
  const executerCommande = useCallback((c: CommandeControle, source: "voix" | "texte") => {
    const vocale = voixRef.current.vocale;
    const dire = (texte: string) => {
      setNotice(texte);
      if (source === "voix" && voixRef.current.mode !== "silencieux") vocale.annoncer(texte);
    };
    switch (c.genre) {
      case "stop":
        stop();
        break;
      case "silence":
        vocale.taire();
        break;
      case "repete": {
        const derniere = [...messages].reverse().find((m) => m.role === "assistant" && m.content);
        if (derniere) vocale.relire(derniere.content);
        else dire("Rien à répéter.");
        break;
      }
      case "continue":
        if (!vocale.reprendre()) dire("Rien à reprendre.");
        break;
      case "autorise":
      case "refuse": {
        // Liée à l'approbation courante, et à elle seule : sans demande en
        // attente, ou avec plusieurs, rien n'est tranché.
        const enAttente = messages.flatMap((m) => m.approvals ?? []).filter((a) => a.etat === "attente");
        if (enAttente.length === 0) dire("Aucune autorisation en attente — rien n'a été tranché.");
        else if (enAttente.length > 1) dire(`${enAttente.length} actions attendent une décision : tranche à l'écran.`);
        else {
          decider(enAttente[0].approval_id, c.genre === "autorise");
          dire(c.genre === "autorise" ? `Autorisé : ${enAttente[0].action || enAttente[0].action_type}.` : "Refusé.");
        }
        break;
      }
      case "mode":
        voixRef.current.changerMode(c.mode);
        setNotice(`Mode vocal : ${c.mode === "silencieux" ? "silencieux" : c.mode === "reponses" ? "réponses vocales" : "mains libres"}.`);
        break;
      case "debit":
        voixRef.current.changerDebit(c.sens);
        dire(c.sens === "plus_lent" ? "Je parle plus lentement." : "Je parle plus vite.");
        break;
      case "mission": {
        const derniere = [...messages].reverse().find((m) => m.role === "user");
        if (derniere) setMissionOuverte(derniere.content);
        else dire("Aucune demande à convertir.");
        break;
      }
    }
  }, [messages, stop, decider]);
  commandeRef.current = executerCommande;

  /** Après un échec : la même question, avec le même modèle ou un autre, sans la retaper ni la doubler (A17). */
  const reessayer = useCallback((role?: string) => {
    const derniere = [...messages].reverse().find((m) => m.role === "user");
    if (derniere) void send(derniere.content, undefined, { role });
  }, [messages, send]);

  const regenerate = useCallback(() => {
    // Re-ask the last question; the previous (kept) answer stays in the
    // server-side transcript, so this reads as a follow-up turn rather
    // than pretending the first attempt never happened.
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    if (lastUser) void send(lastUser.content);
  }, [messages, send]);

  const isEmpty = messages.length === 0;
  // La voix passe devant quand elle est le fait du moment : l'opérateur qui
  // parle, sa phrase en transcription, Hermes qui lit sa réponse. Une
  // attente d'accord passe devant tout — c'est elle qu'on doit voir.
  const etatVocal = voix.vocale.etat;
  const activiteVue: Activite = activite === "accord" ? "accord"
    : etatVocal === "operateur" ? "ecoute"
    : etatVocal === "transcription" ? "transcription"
    : voix.vocale.hermesParle && (activite === "repos" || activite === "redaction") ? "parole"
    : activite === "repos" && etatVocal === "ecoute" ? "ecoute"
    : activite;
  const dernierAssistant = [...messages].reverse().find((m) => m.role === "assistant")?.id;
  const titreFil = titreChoisi || (messages.find((m) => m.role === "user")?.content ?? "").split("\n")[0].trim().slice(0, 70);
  const fichiersFil = useMemo(() => fichiersDuFil(messages.map((m) => m.livraison)), [messages]);
  const derniere = messages[messages.length - 1];
  const suite = !derniere || derniere.role !== "assistant" ? "" : suiteProbable({
    reponse: derniere.content, erreur: !!derniere.error || !!derniere.interrupted, plan: derniere.plan, modePlan,
    fichiers: derniere.fichiers?.length ?? 0,
    verifie: !!derniere.toolCalls?.some((t) => /verif|test/i.test(`${t.name} ${JSON.stringify(t.arguments ?? {})}`)),
  });
  const derniersEtapes = [...messages].reverse().find((m) => m.role === "assistant" && m.etapes?.length);

  return (
    <Commenter.Provider value={commenterLigne}>
    <div className="flex h-full min-h-0 gap-4">
      {barreOuverte && (
        <>
          {/* Petit écran : panneau par-dessus, fermé par le fond. */}
          <div className="fixed inset-0 z-20 bg-hermes-bg-deep/60 md:hidden" onClick={() => setBarreOuverte(false)} />
          <div className="fixed inset-y-0 left-0 z-30 md:static md:z-auto">
            <BarreConversations sessionId={sessionId} version={versionListe}
              onOuvrir={(id) => { void switchSession(id); if (window.innerWidth < 768) setBarreOuverte(false); }}
              onNouvelle={() => void newConversation()}
              onSupprimee={(id) => { if (id === sessionId) void newConversation(); }}
              onFermer={() => setBarreOuverte(false)} />
          </div>
        </>
      )}
      {/* ── Conversation column ─────────────────────────────────── */}
      <div className="flex min-w-0 flex-1 flex-col">
        <EnTeteConversation titre={titreFil} sessionId={sessionId} enCours={streaming}
          listeOuverte={barreOuverte} onListe={() => setBarreOuverte((v) => !v)}
          panneauOuvert={railOpen && !aparte} onPanneau={() => { setAparte(null); setRailOpen((v) => !v || !!aparte); }}
          aparteOuvert={!!aparte} onAparte={() => setAparte((a) => (a ? null : { question: "", n: 1 }))}
          onApercu={() => setWebPreviewOpen(true)}
          onJarvis={() => {
            voixRef.current.changerMode("silencieux");
            ouvrirJarvis().catch((e) => setError(`Hermes n'a pas pu s'ouvrir : ${e instanceof Error ? e.message : e}`));
          }}
          ephemere={estEphemere(sessionId)} onEphemere={isEmpty ? () => void newConversation(!estEphemere(sessionId)) : undefined}
          onRenommer={isEmpty || estEphemere(sessionId) ? undefined : (titre) => {
            void conversationClient.annoter(sessionId, { titre: titre || null }).then((rep) => {
              setTitreChoisi(rep.session.title_custom ?? "");
              setVersionListe((v) => v + 1);
            }).catch(() => setError("Le titre n'a pas été enregistré."));
          }} />

        {error && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-hermes-red/30 bg-hermes-red/10 px-3 py-2 text-petit text-hermes-red">
            <span>⚠</span>{error}
          </div>
        )}

        {notice && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-hermes-amber/30 bg-hermes-amber/10 px-3 py-2 text-petit text-hermes-amber">
            <span>ℹ</span>{notice}
            <button onClick={() => setNotice(null)} className="ml-auto text-hermes-amber/70 hover:text-hermes-amber">✕</button>
          </div>
        )}

        {/* mx-auto max-w-5xl: cockpit-shell.tsx gives the Assistant view the
            full centered pane width instead of the usual left-anchored cap
            (isConversation), so this column now actually centers in the
            available space instead of centering inside an already
            left-shifted box. The reading width is capped here, not left
            unbounded, so a 21:9 monitor's extra width goes to genuinely
            centering the chat rather than stretching message lines past a
            comfortable reading length. */}
        <PendantTonAbsence onOuvrir={(id) => void switchSession(id)} />
        <div className="zone-jarvis relative isolate flex min-h-0 flex-1 flex-col">
        {/* Au téléphone seulement, et pendant toute la conversation : sans barre latérale, c'est la seule Nuée à l'écran. Sur
            ordinateur, celle de la barre dit déjà ce que fait l'agent, et le fil reste net. */}
        {telephone && filPret && <FondJarvis activite={activiteVue} accueil={isEmpty} />}
        <div
          ref={scrollRef}
          onScroll={onScroll}
          className="min-h-0 flex-1 overflow-y-auto px-1 py-5"
        >
          <div className="mx-auto w-full max-w-5xl space-y-5">
            {isEmpty ? (
              <EmptyState figure={telephone} onChoisir={(t) => { setInput(t); textareaRef.current?.focus(); }} />
            ) : (
              messages.map((m, position) => (
                <ChoisirDansLeFil.Provider key={m.id} value={!streaming && position === messages.length - 1 ? envoyerDit : null}>
                <MessageRow
                  message={m}
                  garder={m.role === "user"
                    ? m.messageIndex ?? (messages[position + 1]?.messageIndex !== undefined
                      ? messages[position + 1].messageIndex! - 1 : undefined)
                    : m.messageIndex !== undefined ? m.messageIndex + 1 : undefined}
                  pointApres={messages.slice(position + 1).find((s) => (
                    s.livraison && s.livraison.crees.length + s.livraison.modifies.length + s.livraison.supprimes.length > 0
                  ))?.livraison?.point}
                  occupe={streaming}
                  total={messages.length} onOuvrir={(id) => void switchSession(id)}
                  onBrancher={(garder) => void brancher(garder)}
                  onDetacher={(garder) => void assistantClient.detacher(sessionId, garder).then((r) => switchSession(r.session_id))
                    .catch((e) => setError(raisonDuRefus(e)))}
                  onRelecture={!streaming && position === messages.length - 1 && m.role === "assistant" && m.content
                    ? () => ouvrirSuite({ genre: "travail", travail: { genre: "relecture" } }) : undefined}
                  onRetenir={(t) => setCorrection(t)}
                  onModifier={(garder, texte, point) => void modifierMessage(garder, texte, point)}
                  sessionId={sessionId}
                  onReposer={regenerate}
                  onReessayer={!streaming && position === messages.length - 1 ? reessayer : undefined}
                  onDecider={decider}
                  onRepondre={repondre} onTexte={citerDansLaSaisie}
                  onRelire={(t) => voix.vocale.relire(t)}
                  onMission={setMissionOuverte}
                  onFichier={setFichierOuvert}
                  streaming={streaming && m.role === "assistant" && m === messages[messages.length - 1]}
                  orbe={m.id === dernierAssistant ? {
                    libelle: ALLURES[activiteVue].libelle,
                    forme: formeDActivite(activiteVue),
                    detail: detailActivite,
                  } : undefined}
                />
                {!streaming && !estEphemere(sessionId) && position === messages.length - 1 && m.role === "assistant" && messages[position - 1]?.role === "user"
                  && <RappelPropose message={messages[position - 1].content} />}
                </ChoisirDansLeFil.Provider>
              ))
            )}
            {!streaming && derniere?.role === "assistant" && (
              <OuTuEnEtais sessionId={sessionId} dernier={Date.parse(derniere.timestamp) || undefined} />
            )}
            <div ref={endRef} />
          </div>
        </div>
        </div>

        {/* ── Saisie ────────────────────────────────────────────── */}
        <div className="px-1 pb-1 pt-2">
         <div className="mx-auto w-full max-w-5xl">
          <FileAttente file={fileAttente} onChange={setFileAttente} onMaintenant={(m) => void corriger(m)} />
          {modePlan && !isEmpty && !streaming && derniere?.role === "assistant" && derniere.content && (
            <PlanAAnnoter key={derniere.id} plan={derniere.content} onLancer={(t) => { setModePlan(false); void send(t); }} onRevoir={(t) => void send(t)} />
          )}
          <SousTitres voix={voix} />
          {correction !== null && <RetenirCorrection key={correction} sessionId={sessionId} texte={correction} onFermer={() => setCorrection(null)} />}
          <PassageSelectionne zone={scrollRef} onDemander={(t) => { if (streaming) citerDansLaSaisie(t); else void send(t); }} onCiter={citerDansLaSaisie} />
          {/* Lot 10 : au-delà de 85 % de la fenêtre, le proposer avant que
              les schémas d'outils ne soient tronqués — sur une mesure ou une
              estimation étiquetée, jamais sur rien. */}
          {!streaming && jauge.fenetre && jauge.courant?.valeur != null
            && (jauge.courant.valeur / jauge.fenetre) * 100 >= seuilEffectif(jauge.fenetre, jauge.seuil).pct - (jauge.seuil ? 5 : 0) && (
            <div role="status" data-testid="alerte-contexte"
              className="mb-2 flex items-center gap-2 rounded-lg border border-hermes-red/30 bg-hermes-red/[0.06] px-3 py-1.5 text-petit">
              <span className="min-w-0 flex-1 text-hermes-text">
                Contexte à {jauge.courant.nature === "estimee" ? "≈" : ""}{Math.round((jauge.courant.valeur / jauge.fenetre) * 100)} % de la fenêtre :
                {jauge.seuil
                  ? ` compaction automatique à ${Math.round(seuilEffectif(jauge.fenetre, jauge.seuil).pct)} % (${jauge.seuil.jetons.toLocaleString("fr-FR")} jetons) — ou maintenant, à un moment choisi.`
                  : " compacter garde l'essentiel et rend de la place."}
              </span>
              <button onClick={() => { setInput("/compress"); textareaRef.current?.focus(); }}
                className="rounded-md border border-hermes-red/40 px-2 py-0.5 font-mono text-mini libelle text-hermes-red hover:bg-hermes-red/10">
                /compact
              </button>
            </div>
          )}
          {propositionMission && (
            <div role="status" data-testid="proposition-mission"
              className="mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-hermes-violet/30 bg-hermes-violet/[0.07] px-3 py-2 text-petit">
              <Rocket size={11} className="text-hermes-violet" />
              <span className="min-w-0 flex-1 text-hermes-text" title={propositionMission.raisons.join(" · ")}>
                Cette demande ressemble à une mission ({propositionMission.raisons.slice(0, 2).join(", ")}).
              </span>
              <button onClick={() => { setMissionOuverte(propositionMission.texte); setPropositionMission(null); }}
                className="rounded-md border border-hermes-violet/40 px-2 py-0.5 font-mono text-mini libelle text-hermes-violet hover:bg-hermes-violet/15">
                Lancer en mission
              </button>
              <button onClick={() => { sansDetectionRef.current = true; const t = propositionMission.texte; setPropositionMission(null); void send(t); }}
                className="rounded-md border border-hermes-border px-2 py-0.5 font-mono text-mini libelle text-hermes-muted hover:text-hermes-cyan">
                Envoyer au chat
              </button>
              <button onClick={() => setPropositionMission(null)} aria-label="Ignorer" className="text-hermes-dim hover:text-hermes-text">✕</button>
            </div>
          )}
          <Composeur attente={streaming && activiteVue === "accord" ? "accord" : questionOuverte ? "question" : null}
            ecoute={etatVocal === "ecoute" || etatVocal === "operateur"} champ={textareaRef} valeur={input} onChange={setInput} sessionId={sessionId} enCours={streaming}
            pret={!lecture.length && (!!input.trim() || attachments.length > 0)} modePlan={modePlan} onModePlan={setModePlan}
            suggestion={streaming ? "" : suite} dernierMessage={[...messages].reverse().find((m) => m.role === "user")?.content ?? ""}
            commandes={extraCommands} onCommande={runSlashCommand}
            onEnvoyer={(t) => void send(t)} onStop={stop} onFichiers={joindre}
            onFile={(t) => {
              // Une commande de contrôle (`/stop`, `/autorise`) agit tout de suite, elle n'attend pas la fin du tour.
              if (reconnaitreSlash(t.trim()) || lireSuite(t)) { void send(t); return; }
              // L'agent attend une réponse : ce qu'on tape en est une.
              if (questionOuverte && t.trim()) { setInput(""); repondre(questionOuverte.id, questionOuverte.multiple ? [t.trim()] : t.trim()); return; }
              const m = { id: uid(), texte: t.trim() };
              setInput("");
              // L'agent la reçoit en plein travail ; s'il ne peut pas (réponse directe, tour qui se termine), elle attend son tour.
              void conversationClient.orienter(sessionId, m.texte).catch(() => ({ recue: false }))
                .then(({ recue }) => { if (!recue) setFileAttente((f) => [...f, m]); });
            }}
            avant={<AttachmentChips attachments={attachments} lecture={lecture} onRemove={(id) => setAttachments((prev) => prev.filter((a) => a.id !== id))} />}
            outils={<>
              <ModeDAccord sessionId={sessionId} modePlan={modePlan} onModePlan={setModePlan} style={styleReponse} onStyle={setStyleReponse} />
              <AttachButton onFichiers={joindre} />
              {/* Sans détection de parole côté serveur, la dictée du
                  navigateur reste : moins bien, mais pas rien. */}
              {voix.disponible ? <MicroAssistant voix={voix} /> : (
                <VoiceButton onResult={(text) => setInput((prev) => (prev ? `${prev} ${text}` : text))} onError={setError} />
              )}
            </>}
            droite={<>
              <JaugeContexte courant={jauge.courant} avant={jauge.avant} pic={jauge.pic} fenetre={jauge.fenetre} enDirect={jauge.enDirect} seuil={jauge.seuil} />
              {lastResume && sessionId && (
                <ResumeBadge sessionId={sessionId} etat={lastResume} onOpen={() => setContextPanelOpen(true)} />
              )}
              {rolesFailed && (
                <button type="button" onClick={() => void refetchRoles()} className="chat-outil !text-hermes-amber"><RefreshCw size={14} aria-hidden /> Relire les modèles</button>
              )}
              <ModelPicker models={models} value={selection} onChange={setSelection} cloud={cloudData?.services ?? []}
                onReflexionModele={(tag, active) => setReflexionModele.mutate({ tag, active })} />
            </>} />
         </div>
        </div>
      </div>

      {volet === "encours" && <ToutCeQuiTourne onFermer={() => setVolet(null)} onConversation={(id) => void switchSession(id)} />}
      {volet === "pages" && <GaleriePages onFermer={() => setVolet(null)} onTexte={citerDansLaSaisie} />}
      {documentOuvert && sessionId && <DocumentVivant key={sessionId} sessionId={sessionId} onFermer={() => setDocumentOuvert(false)} />}

      {/* ── Panneau : ce que la conversation a sous la main ─────── */}
      {aparte && (
        <Aparte key={sessionId} sessionId={sessionId} demande={aparte} onFermer={() => { setAparte(null); textareaRef.current?.focus(); }}
          onCiter={(t) => { if (window.innerWidth < 1024) setAparte(null); citerDansLaSaisie(t); }}
          onAuGrand={(q) => { setAparte(null); ouvrirSuite({ genre: "travail", travail: { genre: "fond", texte: q } }); }} />
      )}
      {railOpen && !documentOuvert && !aparte && (
        <>
        <div className="fixed inset-0 z-30 bg-hermes-bg-deep/60 lg:hidden" onClick={() => setRailOpen(false)} />
        <aside aria-label="Détails de la conversation" className="chat-panneau flex max-lg:fixed max-lg:inset-y-0 max-lg:right-0 max-lg:z-40 max-lg:w-[min(88vw,340px)] max-lg:bg-hermes-bg-deep max-lg:pr-4 max-lg:pt-[max(12px,env(safe-area-inset-top))]">
          <button type="button" onClick={() => setRailOpen(false)} className="min-h-[44px] self-end px-3 text-corps text-hermes-muted lg:hidden">Fermer</button>
          <ProjectPanel sessionId={sessionId} onOuvrirConversation={(id) => void switchSession(id)} />
          <div className="flex flex-wrap gap-x-5 px-3">
            <button type="button" onClick={() => setVolet("encours")} className="min-h-10 text-corps text-hermes-text underline underline-offset-4 hover:text-hermes-text-bright">Tout ce qui tourne</button>
            <button type="button" onClick={() => setVolet("pages")} className="min-h-10 text-corps text-hermes-text underline underline-offset-4 hover:text-hermes-text-bright">Mes mini-pages</button>
          </div>
          <PanneauTravaux sessionId={sessionId} onOuvrir={(id) => void switchSession(id)} />
          <Sommaire messages={messages} />
          {dernierPlan && (
            <RailPanel title="Plan de l'agent" icon={<ListChecks size={14} />}>
              <PlanDeLAgent plan={dernierPlan}
                onReprendre={!streaming && planInacheve(dernierPlan)
                  ? () => void send("Reprends le plan là où il s'est arrêté, sans refaire ce qui est terminé.") : undefined} />
            </RailPanel>
          )}
          {fichiersFil.length > 0 && (
            <RailPanel title="Fichiers de cette conversation" icon={<Files size={14} />}>
              <FichiersDuFil fichiers={fichiersFil} onOuvrir={setFichierOuvert} />
            </RailPanel>
          )}
          <ModificationsDuFil sessionId={sessionId} streaming={streaming} />
          {derniersEtapes && (
            <RailPanel title="Ce que fait l'agent" icon={<ListTree size={14} />}>
              <DerouleDuTour etapes={derniersEtapes.etapes!} mesures={derniersEtapes.mesures} />
            </RailPanel>
          )}
          <details className="chat-details">
            <summary className="chat-repli">Détails techniques</summary>
            <div className="flex flex-col gap-4 pt-2">
              <RailPanel title="Atelier de l'agent" icon={<ShieldCheck size={14} />}>
                <BilanAtelier sessionId={sessionId} />
              </RailPanel>
              <RailPanel title="Corrections retenues" icon={<BookmarkPlus size={14} />}>
                <PanneauCorrections sessionId={sessionId} />
              </RailPanel>
              <RailPanel title="Cerveau & contexte" icon={<Brain size={11} />}>
                {lastRouting?.model ? (
                  <div className="space-y-2">
                    <div className="font-mono text-petit text-hermes-text-bright">{lastRouting.model}</div>
                    <div className="flex flex-wrap gap-1">
                      <Chip tone={lastRouting.runtime ? "violet" : undefined}>
                        {lastRouting.runtime ? "Hermes Agent" : "direct"}
                      </Chip>
                      <Chip>{lastRouting.tier}</Chip>
                      <Chip>{lastRouting.role}</Chip>
                      {lastRouting.thinking && <Chip tone="violet">raisonnement</Chip>}
                      {lastRouting.reasoningIgnored?.length > 0 && (
                        <span title="Hermes Agent répond avec son propre réglage de raisonnement (~/.hermes/config.yaml) : passe en moteur « Direct » pour appliquer ceux-ci">
                          <Chip tone="amber">réglages de réflexion non appliqués</Chip>
                        </span>
                      )}
                    </div>
                    {lastRouting.reason && (
                      <p className="text-mini leading-relaxed text-hermes-muted">{lastRouting.reason}</p>
                    )}
                    {lastRouting.decisionId && <ModelesEcartes id={lastRouting.decisionId} />}
                  </div>
                ) : (
                  <Placeholder>Le modèle sera choisi au premier message.</Placeholder>
                )}
              </RailPanel>

              <RailPanel title="Contexte du tour" icon={<ScanSearch size={14} />}>
                <InspecteurContexte inspection={dernierInspection} contexte={lastContext ?? undefined} />
              </RailPanel>
              {voix.disponible && (
                <RailPanel title="Voix" icon={<Volume2 size={14} />}>
                  <ChoixModeVocal voix={voix} />
                  <PanneauVoix voix={voix} />
                </RailPanel>
              )}
            </div>
          </details>
        </aside>
        </>
      )}

      {sessionPickerOpen && (
        <SessionPicker
          currentSessionId={sessionId}
          onPick={(id) => void switchSession(id)}
          onClose={() => setSessionPickerOpen(false)}
          // Erasing the conversation you are in leaves the app pointing at
          // a session the server no longer has: open a fresh one instead of
          // waiting for the next message to fail.
          onDeleted={() => void newConversation()}
        />
      )}

      {contextPanelOpen && (
        <ContextPanel sessionId={sessionId} onClose={() => setContextPanelOpen(false)} />
      )}

      {helpOpen && <HelpPanel onClose={() => setHelpOpen(false)} extra={extraCommands} />}

      {missionOuverte !== null && (
        <DialogueMission texte={missionOuverte} sessionId={sessionId}
          onFermer={() => setMissionOuverte(null)}
          onCreee={(titre) => { setMissionOuverte(null); setNotice(`Mission créée : ${titre}. Suis-la dans l'Atelier, « En cours ».`); }} />
      )}

      {fichierOuvert !== null && sessionId && (
        <VisionneuseFichier sessionId={sessionId} chemin={fichierOuvert} onFermer={() => setFichierOuvert(null)} />
      )}

      <AnimatePresence>
        {webPreviewOpen && <WebPreviewPanel onClose={() => setWebPreviewOpen(false)} />}
      </AnimatePresence>
    </div>
    </Commenter.Provider>
  );
}

/* ── Message ─────────────────────────────────────────────────────── */

function PropositionCard({ proposition }: { proposition: ActionProposeeDTO }) {
  type Etat = "offerte" | "en_cours" | "aegis" | "faite" | "non_verifiee" | "refusee" | "ignoree";
  const [etat, setEtat] = useState<Etat>("offerte");
  const [detail, setDetail] = useState("");

  const confirmer = async () => {
    setEtat("en_cours");
    try {
      const r = await conversationClient.confirmerAction(proposition.id);
      if (r.en_attente_aegis) {
        // Aegis veut sa propre validation : ce clic n'en tient pas lieu.
        setEtat("aegis");
        setDetail(r.mutation?.reason || "validation humaine requise");
      } else if (r.executed && r.verified) {
        setEtat("faite");
        setDetail(r.verification?.detail || "vérifié par relecture");
      } else if (r.executed) {
        // `executed` seul ne prouve rien : on dit ce qui manque.
        setEtat("non_verifiee");
        setDetail(r.verification?.detail || r.reason || "résultat non relu");
      } else {
        setEtat("refusee");
        setDetail(r.reason || r.mutation?.reason || "non exécuté");
      }
    } catch (e) {
      setEtat("refusee");
      setDetail(e instanceof Error ? e.message : String(e));
    }
  };

  if (etat === "ignoree") return null;
  const bouton = (libelle: string) => (
    <button onClick={() => void confirmer()}
      className="rounded border border-hermes-cyan/40 px-2 py-0.5 font-mono text-mini libelle
        text-hermes-cyan hover:bg-hermes-cyan/10">{libelle}</button>
  );
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-hermes-violet/30
      bg-hermes-violet/[0.07] px-3 py-2 text-petit text-hermes-text">
      <span className="font-medium">{proposition.libelle}</span>
      {etat === "offerte" && (
        <>
          {bouton("Confirmer")}
          <button onClick={() => setEtat("ignoree")}
            className="rounded px-2 py-0.5 font-mono text-mini libelle               text-hermes-dim hover:text-hermes-text">Ignorer</button>
        </>
      )}
      {etat === "en_cours" && <span className="font-mono text-mini text-hermes-dim">exécution…</span>}
      {etat === "aegis" && (
        <>
          <span className="font-mono text-mini text-hermes-amber">
            ⏳ Aegis : {detail} — approuver dans Sécurité, puis réessayer
          </span>
          {bouton("Réessayer")}
        </>
      )}
      {etat === "faite" && <span className="font-mono text-mini text-hermes-green">✓ {detail}</span>}
      {etat === "non_verifiee" && (
        <span className="font-mono text-mini text-hermes-amber">⚠ exécuté, non vérifié : {detail}</span>
      )}
      {etat === "refusee" && <span className="font-mono text-mini text-hermes-red">✗ {detail}</span>}
    </div>
  );
}

function MessageRow({ message, streaming, sessionId, onReposer, onReessayer, onDecider, onRepondre, onTexte, onRelire, onMission, onFichier, orbe, garder, pointApres, occupe, total, onOuvrir, onBrancher, onModifier, onDetacher, onRelecture, onRetenir }: {
  message: ChatMessage; streaming: boolean; sessionId: string;
  /** Repose la dernière question, une fois l'accès manquant accordé. */
  onReposer: () => void;
  /** Sous la dernière réponse seulement : reprendre après un échec, avec le même modèle ou un autre. */
  onReessayer?: (role?: string) => void;
  /** Combien de messages une branche reprend ici ; inconnu tant que le serveur n'a pas numéroté. */
  garder?: number;
  /** Le point de retour du premier tour suivant qui a touché aux fichiers. */
  pointApres?: string;
  occupe: boolean;
  /** Combien de messages en tout : rien à résumer après le dernier. */
  total: number;
  onOuvrir: (id: string) => void;
  onBrancher: (garder: number) => void;
  onModifier: (garder: number, texte: string, point?: string) => void;
  onDetacher: (garder: number) => void;
  /** Sous la dernière réponse seulement : c'est elle que la relecture juge. */
  onRelecture?: () => void;
  onRetenir: (texte: string) => void;
  /** La dernière réponse porte l'orbe : à la place des trois points tant
   *  que rien n'est écrit, à la place de l'avatar ensuite. */
  orbe?: { libelle: string; detail: string; forme: Forme };
  onDecider: (id: string, approuve: boolean, racineDeProjet?: string, toujours?: boolean) => void;
  onRepondre: (id: string, reponse: string | string[] | null) => void;
  /** Une mini-application propose un texte pour la saisie. */
  onTexte: (t: string) => void;
  onRelire: (texte: string) => void;
  onMission: (texte: string) => void;
  onFichier: (chemin: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [edition, setEdition] = useState(false);
  // §9.3 Lot D, item 20 : l'avis de l'opérateur, la donnée brute que rien
  // ne recueillait. Local à la ligne : c'est le serveur qui fait foi — et
  // relu au rechargement, faute de quoi le pouce donné disparaissait.
  const [avis, setAvis] = useState<1 | -1 | null>(message.avisInitial ?? null);
  const [avisErreur, setAvisErreur] = useState(false);
  const donnerAvis = (note: 1 | -1) => {
    if (message.messageIndex === undefined || !sessionId) return;
    setAvisErreur(false);
    conversationClient.avis(sessionId, message.messageIndex, note)
      .then(() => setAvis(note))
      .catch(() => setAvisErreur(true));
  };
  const isUser = message.role === "user";
  // Tant que rien n'est écrit, l'orbe tient la place des trois points.
  const orbeAuxPoints = !!orbe && streaming && !message.content;
  // La pensée se lit à sa place : vivante sous les gestes déjà faits, puis rangée au-dessus d'eux.
  const penseVif = orbeAuxPoints && !!message.thinking && orbe?.forme === "pense";
  // Le geste en cours a déjà sa ligne, ou sa carte : une seconde dirait la même chose dessous.
  const gesteVisible = [...(message.toolCalls ?? []), ...(message.searches ?? [])].some((a) => a.result === undefined)
    || penseVif || !!message.approvals?.some((a) => a.etat === "attente") || !!message.questions?.some((q) => q.etat === "attente");
  const attente = streaming ? attenteDuTour(message.metriquesVives) : null;
  const corps = useRef<HTMLDivElement>(null);

  const { pieces, texte: question } = useMemo(
    () => (isUser ? separerPieces(message.content) : { pieces: [], texte: message.content }), [isUser, message.content]);

  const copy = useCallback(() => {
    void navigator.clipboard?.writeText(message.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    });
  }, [message.content]);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
      id={`msg-${message.id}`}
      className={`group flex gap-3 ${isUser ? "justify-end" : ""}`}
    >
      {!isUser && (
        <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center" role="img" aria-label="Hermes">
          <span aria-hidden className="block h-3 w-3 rotate-45 border-2 border-hermes-sodium" />
        </div>
      )}

      <div className={`min-w-0 ${isUser ? "max-w-[78%]" : "max-w-[calc(100%-2.75rem)] flex-1"}`}>
        {isUser ? (
          <div>
            {message.attachments && message.attachments.length > 0 && (
              <div className="mb-1.5 flex flex-wrap justify-end gap-1.5">
                {message.attachments.map((a) => (
                  <span key={a.id} className="rounded-md border border-hermes-cyan/25 bg-hermes-cyan/[0.06]
                    px-2 py-1 font-mono text-mini text-hermes-muted">{a.name}</span>
                ))}
              </div>
            )}
            {edition && garder !== undefined ? (
              <EditionMessage texte={message.content} point={pointApres} onAnnuler={() => setEdition(false)}
                onValider={(texte, point) => { setEdition(false); onModifier(garder, texte, point); }} />
            ) : (
            <div className="border border-hermes-border bg-hermes-surface px-5 py-3 text-lu leading-relaxed text-hermes-text-bright">
              {/* Une conversation rouverte n'a que le texte envoyé, fichiers compris : ils se replient ici. */}
              {pieces.map((p, i) => (
                <details key={`${i}-${p.nom}`} className="mb-2 text-corps">
                  <summary className="cursor-pointer text-hermes-muted hover:text-hermes-text">{p.nom}</summary>
                  <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap text-petit text-hermes-muted">{p.texte}</pre>
                </details>
              ))}
              <MarkdownMessage content={question} />
            </div>
            )}
            <div className={`mt-1 flex justify-end gap-2 transition-opacity ${message.suggestionMission || demandeLongue(message.content) ? "" : "opacity-0 group-hover:opacity-100"}`}>
              {(message.suggestionMission || demandeLongue(message.content)) && (
                <span className="font-mono text-mini text-hermes-dim">
                  {message.suggestionMission ? "pourrait être une mission" : "demande longue — une mission la suivrait mieux"}
                </span>
              )}
              <button onClick={() => onMission(message.content)} title="Convertir cette demande en mission"
                className="flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-mini
                  libelle text-hermes-dim hover:text-hermes-cyan">
                <Rocket size={9} /> Mission
              </button>
              <button onClick={() => onRetenir(message.content)} title="En faire une règle, relue dans les prochaines conversations"
                className="flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-mini
                  libelle text-hermes-dim hover:text-hermes-cyan">
                <BookmarkPlus size={9} /> Retenir
              </button>
              {garder !== undefined && !occupe && !edition && (
                <button onClick={() => setEdition(true)} title="Modifier ce message et relancer dans une nouvelle conversation"
                  className="flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-mini
                    libelle text-hermes-dim hover:text-hermes-cyan">
                  <Pencil size={9} /> Modifier
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="min-w-0">
            {message.thinking && !penseVif && <ThinkingBlock text={message.thinking} live={false} />}
            {message.searches?.map((s, i) => (
              <SearchBlock key={`${s.query}-${i}`} entry={s} />
            ))}
            {message.toolCalls && <AppelsOutils appels={message.toolCalls} enCours={streaming} />}
            {(message.toolCalls || message.cartes) && <CartesVivantes appels={message.toolCalls} gardees={message.cartes} onTexte={onTexte} />}
            {message.approvals?.map((a) => (
              <CarteAccord key={a.approval_id} accord={a} onDecider={onDecider} />
            ))}
            {message.questions?.map((q) => <CarteQuestion key={q.id} q={q} onRepondre={onRepondre} />)}
            {penseVif && <ThinkingBlock text={message.thinking ?? ""} live />}

            {message.content ? (
              <div className="relative">
                <div ref={corps}>
                <EnTrainDEcrire.Provider value={streaming}>
                  {streaming ? <MarkdownMessage content={message.content} /> : <CorpsDeReponse contenu={message.content} debutFinal={message.debutFinal} />}
                </EnTrainDEcrire.Provider>
                </div>
                {streaming && (motsCondenses() ? <Condensation hote={corps} /> : <span className="hermes-caret" />)}
              </div>
            ) : null}
            {orbeAuxPoints && orbe ? (
              !gesteVisible && <LigneDeGeste key={(attente ?? orbe).forme} enCours {...(attente ?? { forme: orbe.forme, verbe: enVerbe(orbe.libelle), cible: orbe.detail })} />
            ) : streaming && attente ? <LigneDeGeste key={attente.forme} enCours {...attente} /> : null}

            {message.error && (
              <EchecDuTour erreur={message.error} modele={message.routing?.model} onReessayer={onReessayer} />
            )}

            {message.consignes?.map((c, i) => (
              <p key={i} className="mb-2 border-l-2 border-hermes-amber/60 pl-3 text-corps text-hermes-muted">
                <span className="text-hermes-amber">Ta consigne, reçue en cours de route :</span> {c}
              </p>
            ))}

            {message.acces && <CarteAccesDossier dossiers={message.acces} onOuvert={onReposer} />}

            {message.proposition && <PropositionCard proposition={message.proposition} />}

            {!streaming && message.souvenirs && <SouvenirsUtilises souvenirs={message.souvenirs} />}

            {!streaming && message.sansOutil && <DireSansOutil phrase={message.sansOutil} />}
            {!streaming && message.echecTu && <EchecTu {...message.echecTu} />}
            {!streaming && message.references && <ReferencesRelues {...message.references} />}

            {!streaming && message.livraison && sessionId && (
              <CarteLivraison sessionId={sessionId} livraison={message.livraison}
                outilsEcriture={(message.fichiers?.length ?? 0) > 0} />
            )}
            {!streaming && sessionId && toucheUnePage(message.livraison) && <PreuveEnImage sessionId={sessionId} />}

            {!streaming && (message.fichiers?.length || fichiersProduits(message.toolCalls).length > 0) && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-mini libelle text-hermes-dim"
                  title={message.fichiers ? "Relus sur le disque après le tour" : "D'après les résultats des outils"}>
                  Fichiers produits{message.fichiers ? " · vérifiés sur disque" : ""}
                </span>
                {(message.fichiers ?? fichiersProduits(message.toolCalls).map((c) => ({ chemin: c, existe: null }) as FichierVerifie))
                  .map((f) => f.existe === true && f.modifie === false ? (
                    <span key={f.chemin}
                      title="L'outil a annoncé cette écriture, mais le fichier n'a pas changé pendant le tour — écrite ailleurs (conteneur de l'agent) ou refusée"
                      className="rounded-md border border-hermes-amber/40 bg-hermes-amber/[0.07] px-2 py-0.5 font-mono text-mini text-hermes-amber">
                      ⚠ {f.chemin.split(/[\\/]/).pop()} — inchangé{f.hote ? " sur la machine" : ""}
                    </span>
                  ) : f.existe === false ? (
                    <span key={f.chemin} title="L'outil a annoncé cette écriture ; le fichier n'existe pas sur le disque"
                      className="rounded-md border border-hermes-red/40 bg-hermes-red/[0.07] px-2 py-0.5 font-mono text-mini text-hermes-red">
                      ✗ {f.chemin.split(/[\\/]/).pop()} — absent du disque
                    </span>
                  ) : (
                    <button key={f.chemin} onClick={() => onFichier(f.chemin)}
                      title={`Ouvrir ${f.chemin}${f.octets !== undefined ? ` (${f.octets} o sur le disque)` : ""}`}
                      className="rounded-md border border-hermes-cyan/30 bg-hermes-cyan/[0.06] px-2 py-0.5
                        font-mono text-mini text-hermes-cyan hover:bg-hermes-cyan/15">
                      {f.existe ? "✓ " : ""}{f.chemin.split(/[\\/]/).pop()}{f.hote ? " · machine" : ""}
                    </button>
                  ))}
              </div>
            )}

            {!streaming && message.etapes && message.etapes.length > 0 && (
              <DerouleDuTour etapes={message.etapes} mesures={message.mesures} />
            )}

            {(() => {
              const st = statutUnifie({
                statutTour: message.statutTour, metriquesVives: message.metriquesVives,
                approbationEnAttente: message.approvals?.some((a) => a.etat === "attente"), error: message.error,
              });
              // En direct, l'essaim et la jauge le disent déjà.
              if (!st || st.ton === "ok" || (streaming && st.ton === "actif")) return null;
              const ton = st.ton === "erreur" ? "text-hermes-red" : st.ton === "alerte" ? "text-hermes-amber" : "text-hermes-cyan";
              return (
                <div className={`mt-1 font-mono text-mini libelle ${ton}`} data-testid="statut-tour"
                  title={message.raisonFin || undefined}>
                  ● {st.libelle}
                </div>
              );
            })()}

            {message.role === "assistant" && (
              <InspecteurTour metriques={message.metriques} vives={message.statutTour === "en_cours" && !streaming ? message.metriquesVives : undefined}
                statut={message.statutTour} modele={message.routing?.model || message.provenance?.model}
                runtime={message.routing ? (message.routing.runtime ? "hermes-agent-acp" : "direct") : message.provenance?.runtime}
                raisonFin={message.raisonFin} />
            )}

            {!message.etapes && message.provenance && (
              <CeQuiAServi model={message.provenance.model} runtime={message.provenance.runtime}
                outils={message.provenance.outils} accords={message.provenance.accords} />
            )}

            {message.interrupted && (
              <p className="mt-1.5 text-petit text-hermes-amber">Interrompue : la réponse est partielle.</p>
            )}

            {message.content && !streaming && (
              <div className="chat-gestes">
                <button type="button" onClick={copy}>{copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}{copied ? "Copié" : "Copier"}</button>
                {garder !== undefined && !occupe && (
                  <button type="button" onClick={() => onBrancher(garder)} title="Ouvrir une nouvelle conversation qui reprend tout jusqu'ici ; celle-ci ne change pas">
                    <GitBranch size={14} aria-hidden /> Repartir d&apos;ici
                  </button>
                )}
                {garder !== undefined && garder > 2 && !occupe && (
                  <button type="button" onClick={() => onDetacher(garder)} title="Ouvrir une conversation avec ce seul échange, pour y suivre ce sujet">
                    <Split size={14} aria-hidden /> Détacher
                  </button>
                )}
                {garder !== undefined && !occupe && <ResumerDici sessionId={sessionId} garder={garder} total={total} onOuvrir={onOuvrir} />}
                {onRelecture && <button type="button" onClick={onRelecture} title="Un regard neuf vérifie cette réponse à part, sans la croire">
                  <SearchCheck size={14} aria-hidden /> Faire relire</button>}
                <button type="button" onClick={() => onRelire(message.content)} title="Lire à voix haute"><Volume2 size={14} aria-hidden /> Écouter</button>
                {message.role === "assistant" && message.messageIndex !== undefined && (
                  <>
                    <button type="button" onClick={() => donnerAvis(1)} title="Réponse utile" aria-label="Réponse utile" aria-pressed={avis === 1}
                      className={avis === 1 ? "!text-hermes-green" : ""}><ThumbsUp size={14} aria-hidden /></button>
                    <button type="button" onClick={() => donnerAvis(-1)} title="Réponse pas utile" aria-label="Réponse pas utile" aria-pressed={avis === -1}
                      className={avis === -1 ? "!text-hermes-red" : ""}><ThumbsDown size={14} aria-hidden /></button>
                    {avisErreur && <span className="text-petit text-hermes-red">avis non enregistré</span>}
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>

    </motion.div>
  );
}

/** Un modèle qui réfléchit n'écrit rien d'autre pendant ce temps : la ligne explique l'attente, ses derniers mots montrent
 *  qu'il avance, le reste s'ouvre à la demande. */
function ThinkingBlock({ text, live }: { text: string; live: boolean }) {
  return (
    <LigneDeGeste forme="pense" verbe={live ? "Réfléchit" : "A réfléchi"} enCours={live} apercu={text.trim().slice(-220)}>
      <pre className="pensee">{text}</pre>
    </LigneDeGeste>
  );
}

/** Une vraie recherche de ce tour : affichée dès que le modèle la demande, remplie quand les résultats arrivent. */
function SearchBlock({ entry }: { entry: SearchEntry }) {
  return (
    <LigneDeGeste forme="cherche" verbe={entry.result === undefined ? "Cherche sur le web" : "Cherché sur le web"} cible={entry.query}
      enCours={entry.result === undefined}>
      <pre className="pensee">{entry.result ?? "Les résultats arrivent."}</pre>
    </LigneDeGeste>
  );
}

/** De quoi commencer : des demandes que Hermes sait vraiment servir ici, chacune à compléter ou à envoyer telle quelle. */
const AMORCES: [Forme, string][] = [
  ["memoire", "Où en sont mes projets ? Lis mon coffre et résume-moi ce qui a bougé cette semaine."],
  ["cherche", "Cherche sur le web et compare plusieurs sources : "],
  ["modifie", "Crée une petite application web dans un nouveau dossier : "],
];

function EmptyState({ figure, onChoisir }: { figure: boolean; onChoisir: (texte: string) => void }) {
  return (
    <div className={`flex h-full min-h-[62vh] flex-col items-center px-6 pb-4 text-center ${figure ? "justify-end" : "justify-center"}`}>
      {/* Au téléphone, la figure est le fond du fil (`FondJarvis`) : cette place lui est laissée à l'accueil. */}
      {figure && <div className="mb-4 h-[34vh] w-full" aria-hidden />}
      <h2 className="text-titre font-semibold text-hermes-text-bright">Que veux-tu faire ?</h2>
      <p className="mt-1 text-corps text-hermes-muted"><kbd>/</kbd> pour les commandes, <kbd>@</kbd> pour citer un fichier</p>
      <ul className="mt-5 flex w-full max-w-2xl flex-col gap-2">
        {AMORCES.map(([forme, t]) => (
          <li key={t}><button type="button" onClick={() => onChoisir(t)} className="chat-amorce"><Essaim forme={forme} /> <span>{t.replace(/ : $/, "")}</span>{t.endsWith(" : ") && "…"}</button></li>
        ))}
      </ul>
    </div>
  );
}

/* ── Rail primitives ─────────────────────────────────────────────── */

function Chip({ children, tone }: { children: React.ReactNode; tone?: "violet" | "amber" }) {
  const cls = tone === "violet"
    ? "border-hermes-violet/40 bg-hermes-violet/10 text-hermes-violet"
    : tone === "amber"
      ? "border-hermes-amber/40 bg-hermes-amber/10 text-hermes-amber"
      : "border-hermes-border bg-hermes-elevated/60 text-hermes-muted";
  return (
    <span className={`rounded border px-1.5 py-0.5 font-mono text-mini uppercase tracking-wider ${cls}`}>
      {children}
    </span>
  );
}

/* ── Contexte, mission, fichiers ─────────────────────────────────── */

/** Ce que le dernier tour a réellement envoyé, distingué de l'estimation
 *  et de ce qui reste hors de vue (2026-10-08). Sur le chemin du harnais,
 *  l'historique et la compression vivent dans la session de l'agent :
 *  les afficher ici serait inventer. */
function InspecteurContexte({ inspection, contexte }: {
  inspection?: InspectionContexte;
  contexte?: { used_tokens_estimate: number; window: number; used_tokens_mesure?: number };
}) {
  if (!inspection) return <Placeholder>Visible après le premier tour.</Placeholder>;
  const ligne = (k: string, v: React.ReactNode) => (
    <div key={k} className="flex items-baseline justify-between gap-2 font-mono text-mini">
      <span className="text-hermes-dim">{k}</span><span className="text-right text-hermes-text">{v}</span>
    </div>
  );
  const e = inspection.envoye;
  const car = (n: unknown) => (typeof n === "number" ? `${n.toLocaleString("fr-FR")} car.` : String(n));
  return (
    <div className="space-y-1">
      {ligne("chemin", inspection.chemin === "harnais" ? "Hermes Agent (ACP)" : "direct")}
      {ligne("projet", inspection.projet ?? "aucun")}
      <div className="pt-1 font-mono text-mini libelle text-hermes-dim">Envoyé (mesuré)</div>
      {inspection.chemin === "harnais" ? <>
        {ligne("message", car(e.message_car))}
        {Number(e.rattrapage_car) > 0 && ligne("rattrapage d'historique", car(e.rattrapage_car))}
        {Number(e.consignes_session_car) > 0 && ligne("consignes de session", car(e.consignes_session_car))}
      </> : <>
        {ligne("consignes système", car(e.consignes_systeme_car))}
        {ligne("résumé injecté", e.resume_injecte ? "oui" : "non")}
        {ligne("messages d'historique", String(e.messages_historique))}
        {ligne("total", car(e.caracteres))}
      </>}
      {inspection.connaissances_injectees?.elements && inspection.connaissances_injectees.elements.length > 0 && <>
        <div className="pt-1 font-mono text-mini libelle text-hermes-dim">Souvenirs et notes servis</div>
        {inspection.connaissances_injectees.elements.map((el) => ligne(
          `${el.genre}${el.source?.memory_id ? ` ${el.source.memory_id.slice(0, 8)}` : ""}`,
          el.etat === "omis" ? `omis — ${el.raison}` : el.etat))}
        {inspection.connaissances_injectees.envoye_ce_tour === false && (
          <p className="text-mini leading-snug text-hermes-muted">Déjà dans la session d&apos;agent, inchangé.</p>
        )}
      </>}
      {inspection.outils_offerts && inspection.outils_offerts.length > 0 && (
        ligne("outils offerts", inspection.outils_offerts.length)
      )}
      {inspection.projet_injecte && !inspection.projet_injecte.erreur && <>
        <div className="pt-1 font-mono text-mini libelle text-hermes-dim">Espace projet (mesuré)</div>
        {ligne("injecté", inspection.chemin === "harnais" && inspection.projet_injecte.envoye_ce_tour === false
          ? "déjà dans la session d'agent" : car(inspection.projet_injecte.injecte_car ?? 0))}
        {inspection.projet_injecte.instructions && ligne("consignes", inspection.projet_injecte.instructions.etat)}
        {(inspection.projet_injecte.documents ?? []).map((d) => ligne(d.nom, d.etat === "omis" ? `omis — ${d.raison}` : d.etat))}
      </>}
      {contexte && <>
        <div className="pt-1 font-mono text-mini libelle text-hermes-dim">Fenêtre</div>
        {contexte.used_tokens_mesure ? ligne("occupée (mesurée)",
          `${contexte.used_tokens_mesure.toLocaleString("fr-FR")} / ${contexte.window.toLocaleString("fr-FR")}`) : null}
        {ligne("estimation", `${contexte.used_tokens_estimate.toLocaleString("fr-FR")} / ${contexte.window.toLocaleString("fr-FR")}`)}
      </>}
      {inspection.mesure && inspection.mesure.appels_modele ? <>
        <div className="pt-1 font-mono text-mini libelle text-hermes-dim">Tour (llama-server)</div>
        {ligne("appels au modèle", String(inspection.mesure.appels_modele))}
        {ligne("jetons lus", Number(inspection.mesure.prompt_tokens).toLocaleString("fr-FR"))}
        {ligne("jetons générés", Number(inspection.mesure.completion_tokens).toLocaleString("fr-FR"))}
        {inspection.mesure.debit_tok_s !== undefined && ligne("débit du tour", `${inspection.mesure.debit_tok_s} tok/s, outils compris`)}
      </> : null}
      {inspection.reglage_raisonnement && (inspection.reglage_raisonnement.reasoning_budget_tokens != null
        || inspection.reglage_raisonnement.think === false) ? ligne("réflexion",
          inspection.reglage_raisonnement.think === false ? "coupée"
            : `${inspection.reglage_raisonnement.reasoning_effort ?? "—"} · budget ${inspection.reglage_raisonnement.reasoning_budget_tokens}`) : null}
      {inspection.memoire && <p className="pt-1 text-mini leading-snug text-hermes-muted">Mémoire : {inspection.memoire}</p>}
      {inspection.non_observable && (
        <p className="pt-1 text-mini leading-snug text-hermes-amber">Hors de vue : {inspection.non_observable}</p>
      )}
    </div>
  );
}

/** Convertir une demande en mission — confirmée, jamais lancée d'office.
 *  La mission part dans le projet lié à la conversation. */
function DialogueMission({ texte, sessionId, onFermer, onCreee }: {
  texte: string; sessionId: string; onFermer: () => void; onCreee: (titre: string) => void;
}) {
  const [titre, setTitre] = useState(() => texte.split("\n")[0].slice(0, 80));
  const [corps, setCorps] = useState(texte);
  const [projet, setProjet] = useState<string | null | undefined>(undefined);
  const [demarrer, setDemarrer] = useState(true);
  const [etat, setEtat] = useState<"saisie" | "envoi" | "erreur">("saisie");
  const [erreur, setErreur] = useState("");
  // Sans workspace lié, une mission n'a rien à vérifier sur le disque :
  // le dialogue fait choisir un projet existant ou créer son dossier.
  const [choix, setChoix] = useState<"creer" | "existant">("creer");
  const [nomDossier, setNomDossier] = useState(() => nomDeDossier(texte.split("\n")[0]));
  const [existants, setExistants] = useState<ProjectDTO[]>([]);
  const [existant, setExistant] = useState("");
  useEffect(() => {
    if (!sessionId) { setProjet(null); return; }
    conversationClient.context(sessionId)
      .then((r) => setProjet(r.context?.active_project_id || null))
      .catch(() => setProjet(null));
  }, [sessionId]);
  useEffect(() => {
    if (projet !== null) return;
    projectsClient.list()
      .then((l) => setExistants(l.filter((p) => p.status === "active" && p.validation_status === "valid")))
      .catch(() => setExistants([]));
  }, [projet]);
  const espacePret = !!projet || (choix === "creer" ? !!nomDossier.trim() : !!existant);
  const creer = async () => {
    setEtat("envoi");
    try {
      let projetId = projet;
      if (!projetId && choix === "creer") {
        const r = await conversationClient.creerEspaceMission(sessionId, nomDossier.trim());
        if (!r.success || !r.projet_id) throw new Error(r.error || "Le dossier n'a pas pu être créé.");
        projetId = r.projet_id;
      } else if (!projetId) {
        await conversationClient.bindProject(sessionId, existant);
        projetId = existant;
      }
      await executionsClient.create({
        mode: "mission", texte: corps, titre: titre || undefined, demarrer, projet_id: projetId,
      });
      onCreee(titre || "sans titre");
    } catch (e) {
      setEtat("erreur"); setErreur(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm" onClick={onFermer}>
      <div role="dialog" aria-label="Convertir en mission" onClick={(e) => e.stopPropagation()}
        className="w-[520px] rounded-2xl border border-hermes-border bg-hermes-card p-4 shadow-2xl">
        <h3 className="mb-3 flex items-center gap-2 font-mono text-petit libelle text-hermes-muted">
          <Rocket size={12} className="text-hermes-cyan" /> Convertir en mission
        </h3>
        <label className="mb-1 block font-mono text-mini libelle text-hermes-dim">Titre</label>
        <input value={titre} onChange={(e) => setTitre(e.target.value)}
          className="mb-3 w-full rounded-lg border border-hermes-border bg-hermes-elevated/50 px-3 py-1.5 text-corps text-hermes-text-bright focus:outline-none" />
        <label className="mb-1 block font-mono text-mini libelle text-hermes-dim">Objectif</label>
        <textarea value={corps} onChange={(e) => setCorps(e.target.value)} rows={7}
          className="mb-3 w-full resize-none rounded-lg border border-hermes-border bg-hermes-elevated/50 px-3 py-2 text-petit text-hermes-text-bright focus:outline-none" />
        {projet === null ? (
          <div className="mb-3 rounded-lg border border-hermes-gold/30 bg-hermes-gold/5 px-3 py-2">
            <p className="mb-2 text-petit text-hermes-text">Aucun dossier lié : la mission en a besoin pour que son travail se vérifie sur le disque.</p>
            <label className="mb-1 flex items-center gap-2 text-petit text-hermes-text">
              <input type="radio" name="espace" checked={choix === "creer"} onChange={() => setChoix("creer")} /> Créer un dossier
            </label>
            {choix === "creer" && (
              <div className="mb-2 ml-5 flex items-center gap-1 font-mono text-petit text-hermes-dim">
                Projects/
                <input aria-label="Nom du dossier" value={nomDossier} onChange={(e) => setNomDossier(e.target.value)}
                  className="min-w-0 flex-1 rounded border border-hermes-border bg-hermes-elevated/50 px-2 py-1 text-petit text-hermes-text-bright focus:outline-none" />
              </div>
            )}
            <label className="flex items-center gap-2 text-petit text-hermes-text">
              <input type="radio" name="espace" checked={choix === "existant"} onChange={() => setChoix("existant")}
                disabled={!existants.length} /> Projet existant{!existants.length && " (aucun projet validé)"}
            </label>
            {choix === "existant" && (
              <select aria-label="Projet existant" value={existant} onChange={(e) => setExistant(e.target.value)}
                className="mt-1 ml-5 w-[calc(100%-1.25rem)] rounded border border-hermes-border bg-hermes-elevated/50 px-2 py-1 text-petit text-hermes-text-bright">
                <option value="">— choisir —</option>
                {existants.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.root_path}</option>)}
              </select>
            )}
          </div>
        ) : (
          <p className="mb-2 font-mono text-mini text-hermes-muted">Projet : {projet === undefined ? "…" : projet}</p>
        )}
        <label className="mb-3 flex items-center gap-2 text-petit text-hermes-text">
          <input type="checkbox" checked={demarrer} onChange={(e) => setDemarrer(e.target.checked)} /> Démarrer tout de suite
        </label>
        {etat === "erreur" && <p className="mb-2 text-petit text-hermes-red">{erreur}</p>}
        <div className="flex justify-end gap-2">
          <button onClick={onFermer} className="rounded-lg px-3 py-1.5 font-mono text-mini libelle text-hermes-dim hover:text-hermes-text">Annuler</button>
          <button onClick={creer} disabled={etat === "envoi" || !corps.trim() || projet === undefined || !espacePret}
            className="rounded-lg border border-hermes-cyan/50 bg-hermes-cyan/15 px-3 py-1.5 font-mono text-mini libelle text-hermes-cyan hover:bg-hermes-cyan/25 disabled:opacity-30">
            {etat === "envoi" ? "Création…" : "Créer la mission"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Un nom de dossier tiré du titre : ce que la route accepte (lettres,
 *  chiffres, espaces, « - », « _ », « . »), sans point initial. */
export function nomDeDossier(titre: string): string {
  return titre.normalize("NFC").replace(/[^\p{L}\p{N} ._-]+/gu, " ").replace(/\s+/g, " ")
    .trim().replace(/^[ .-]+/, "").slice(0, 60).trim();
}

/** Un fichier produit par un tour, relu sur le disque du projet — pas le
 *  contenu que le modèle dit avoir écrit. */
function VisionneuseFichier({ sessionId, chemin, onFermer }: { sessionId: string; chemin: string; onFermer: () => void }) {
  const [r, setR] = useState<{ success: boolean; error?: string; chemin?: string; taille?: number; tronque?: boolean; contenu?: string } | null>(null);
  useEffect(() => {
    conversationClient.fichier(sessionId, chemin).then(setR)
      .catch((e) => setR({ success: false, error: e instanceof Error ? e.message : String(e) }));
  }, [sessionId, chemin]);
  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-hermes-bg-deep/70 backdrop-blur-sm" onClick={onFermer}>
      <div role="dialog" aria-label="Fichier produit" onClick={(e) => e.stopPropagation()}
        className="flex max-h-[80vh] w-[760px] flex-col rounded-2xl border border-hermes-border bg-hermes-card shadow-2xl">
        <div className="flex items-center gap-2 border-b border-hermes-border/60 px-4 py-3">
          <code className="min-w-0 truncate font-mono text-petit text-hermes-cyan">{r?.chemin ?? chemin}</code>
          {r?.taille !== undefined && <span className="font-mono text-mini text-hermes-dim">{r.taille} o{r.tronque ? " · tronqué" : ""}</span>}
          <button onClick={onFermer} className="ml-auto text-hermes-dim hover:text-hermes-text">✕</button>
        </div>
        <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap px-4 py-3 font-mono text-petit leading-relaxed text-hermes-muted">
          {r === null ? "lecture…" : r.success ? <LignesCommentables texte={r.contenu ?? ""} fichier={r.chemin ?? chemin} /> : `Lecture impossible : ${r.error}`}
        </pre>
      </div>
    </div>
  );
}

/** Les autres modèles envisagés pour ce tour et pourquoi ils ne l'ont pas été : relus dans l'explicabilité, où le chat
 *  enregistre chaque décision de routage. Repliés, ils ne sont demandés au serveur qu'à l'ouverture. */
function ModelesEcartes({ id }: { id: string }) {
  const [ouvert, setOuvert] = useState(false);
  const { data, isLoading, isError } = useQuery({ queryKey: ["explainability", id], queryFn: () => explainabilityClient.get(id), staleTime: Infinity, enabled: ouvert });
  const autres = data?.alternatives ?? [];
  return (
    <details className="mt-2 text-petit" onToggle={(e) => setOuvert(e.currentTarget.open)}>
      <summary className="cursor-pointer text-hermes-muted hover:text-hermes-text">Modèles écartés</summary>
      {isLoading ? <p className="mt-1 text-hermes-muted">Lecture…</p> : isError ? <p className="mt-1 text-hermes-alarm">Lecture impossible.</p>
        : ouvert && !autres.length ? <p className="mt-1 text-hermes-muted">Aucun autre modèle n&apos;a été envisagé.</p> : null}
      <ul className="mt-1.5 space-y-1.5">
        {autres.map((a) => (
          <li key={a.name}><span className="text-hermes-text" title={a.name}>{nomModele(a.name)}</span>
            <span className="block text-hermes-muted">{a.reason}{a.cons?.length ? ` · ${a.cons.join(", ")}` : ""}</span></li>
        ))}
      </ul>
    </details>
  );
}
