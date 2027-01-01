"use client";

import { useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { usePreferences } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { estEssai } from "@/lib/projets";
import { attenteClient,
  studioClient,
  systemClient,
  missionsClient,
  agentsClient,
  collaborationClient,
  runtimeClient,
  bridgeClient,
  memoryClient,
  knowledgeClient,
  skillsClient,
  toolsClient,
  governanceClient,
  executionClient,
  evolutionClient,
  securityClient,
  subsystemClient,
  ohmypiClient,
  modelIntelligenceClient,
  conversationClient,
  workspaceClient,
  verificationClient,
  monitoringClient,
  projectsClient,
  filesystemBrowseClient,
  gitClient,
  operationsClient,
  checkpointsClient,
  memoireProjetClient,
  researchClient,
  documentsClient,
  cockpitClient,
  explainabilityClient,
} from "@/services/client";
import { CLE_VUE_EXECUTIONS } from "@/hooks/use-executions";
import { intelligenceClient } from "@/services/client";
import type { EvolutionAction, ProjectDTO } from "@/services/client";
import type { ToolHealthSummary } from "@/services/client";
import type {
  Mission,
  Agent,
  CollaborationMessage,
  RuntimeInfo,
  EpisodicMemoryRecord,
  EtatKnowledge,
  ProvenanceNoeud,
  ReponseRecherche,
  SanteKnowledge,
  SkillSelection,
  ToolDefinition,
  ApprobationAegis,
  EntreeJournal,
  ExecutionSummary,
  ExecutionStatistics,
  SystemHealth,
  SystemStatistics,
  KnowledgeGraph,
  Experience,
  ResourceStatus,
  MCPServer,
} from "@/types/hermes";
import type { PolitiqueSecurite } from "@/services/client";
import type { OptionsRecherche } from "@/services/client";

// ── System ──────────────────────────────────────────
export function useSystemHealth() {
  return useQuery<SystemHealth>({ queryKey: ["system", "health"], queryFn: systemClient.health });
}
export function useSystemStatistics() {
  return useQuery<SystemStatistics>({ queryKey: ["system", "statistics"], queryFn: systemClient.statistics });
}
// The Assistant's model picker used to fetch this once in a bare useEffect
// with a swallowed catch: a single failed request (e.g. the backend still
// warming up) left the picker stuck on "Auto only" for the rest of the
// session, silently. react-query's default retry (providers.tsx) gives it
// two more attempts, and isError/refetch let the caller show and recover
// from a real, persistent failure instead of hiding it.
/** L'état du harnais, rafraîchi régulièrement : il change sans action de
 *  l'utilisateur — un backend qui redémarre, une session qui se ferme. */
export function useHarnais() {
  return useQuery({
    queryKey: ["system", "harnais"],
    queryFn: systemClient.harnais,
    refetchInterval: 15_000,
  });
}

export function useSystemModelRoles() {
  return useQuery({ queryKey: ["system", "models"], queryFn: systemClient.models });
}

/** Agents activés + rôles configurés + instantané GPU brut — une lecture
 *  indépendante du moniteur matériel, distincte de `useResourceStatus`. */
// ── Missions ─────────────────────────────────────────
/** Une mission avance sans que l'écran ne demande rien : `/start` ne rend
 *  la main qu'à la fin de l'exécution, des minutes plus tard. Sans
 *  relecture, la liste et le détail restaient figés sur « READY » pendant
 *  toute la mission, et « Pause » — qui n'est permis qu'en RUNNING — ne
 *  s'activait jamais. */
const MISSION_ACTIVE = new Set(["RUNNING", "PLANNING"]);
// ── Agents ───────────────────────────────────────────
export function useAgents() {
  return useQuery<Agent[]>({
    queryKey: ["agents"],
    queryFn: agentsClient.list,
    // Real activity now changes agent status/load (HOS-070) — before this,
    // nothing ever updated it after the initial registration, so polling
    // would have been pointless.
    refetchInterval: 5_000,
  });
}
// ── Collaboration ────────────────────────────────────
export function useCollaborationMessages(mission_id?: string) {
  return useQuery<CollaborationMessage[]>({
    queryKey: ["collaboration", "messages", mission_id],
    queryFn: () => collaborationClient.messages(mission_id ? { mission_id } : undefined),
  });
}
// ── Runtime ──────────────────────────────────────────
export function useRuntimes() {
  return useQuery<RuntimeInfo[]>({ queryKey: ["runtimes"], queryFn: runtimeClient.list });
}
/** La puissance mesurée. Portée par la trame `system.metrics` du flux temps réel (voir `FluxEvenements`) ; la
 *  route ne sert qu'au premier affichage et quand le flux est coupé. */
export function usePuissance() {
  const flux = useCockpitStore((e) => e.wsConnected);
  return useQuery({
    queryKey: ["system", "puissance"],
    queryFn: systemClient.puissance,
    refetchInterval: flux ? false : CADENCE_SECOURS_MS,
    refetchIntervalInBackground: false,
    staleTime: 0,
    // Une route absente (backend plus ancien) se dit vite, sans trois essais.
    retry: 1,
  });
}

/** Sans flux temps réel, les mesures de la barre du haut sont relues par leurs routes, moins souvent : la
 *  demande du 2026-10-28 (0,5 s) est tenue par le flux, qui bat à cette cadence sans une requête de plus. */
export const CADENCE_SECOURS_MS = 2000;

export function useResourcePouls() {
  const flux = useCockpitStore((e) => e.wsConnected);
  return useQuery<ResourceStatus>({
    queryKey: ["runtime", "resources", "pouls"],
    queryFn: runtimeClient.pouls,
    refetchInterval: flux ? false : CADENCE_SECOURS_MS,
    refetchIntervalInBackground: false,
    staleTime: 0,
    retry: 1,
  });
}

export function useResourceStatus() {
  return useQuery<ResourceStatus>({ queryKey: ["runtime", "resources"], queryFn: runtimeClient.resources });
}

/** Real, currently-resident models (HOS-072) — Ollama's own /api/ps,
 *  distinct from the (always-empty in practice, see backend module
 *  docstring) allocation bookkeeping. */
export function useLoadedModels() {
  return useQuery({
    queryKey: ["runtime", "loaded-models"],
    queryFn: runtimeClient.loadedModels,
    refetchInterval: 10_000,
  });
}

export function useUnloadModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: runtimeClient.unloadModel,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["runtime", "loaded-models"] });
      qc.invalidateQueries({ queryKey: ["runtime", "resources"] });
    },
  });
}

// ── Hermes Agent Bridge (HOS-265) ────────────────────
// La negociation coute ~4 s contre le gateway quand l'empreinte du runtime
// a change, et se relit du cache autrement : pas de `refetchInterval`, ce
// serait relancer un sous-processus toutes les N secondes pour une reponse
// qui ne bouge qu'a la mise a jour de l'agent.
export function useBridgeCapabilities() {
  return useQuery({
    queryKey: ["bridge", "capabilities"],
    queryFn: bridgeClient.capabilities,
    staleTime: 5 * 60_000,
  });
}

// Le gateway est deja ouvert quand la negociation a eu lieu : cet appel-la
// est rapide. On rafraichit a l'ouverture de l'ecran, pas en boucle.
export function useAgentVue() {
  return useQuery({
    queryKey: ["bridge", "agent"],
    queryFn: bridgeClient.agent,
    staleTime: 30_000,
    // Un agent qui démarre rend `en_cours` : on relit jusqu'à la vraie réponse, puis on s'arrête.
    refetchInterval: (q) => (q.state.data?.en_cours ? 1_000 : false),
  });
}

// La branche ecrit dans `state.db` cote agent : on reinvalide la vue pour
// que la nouvelle session apparaisse sans rechargement manuel.
export function useBrancherSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ cle, titre }: { cle: string; titre: string }) =>
      bridgeClient.brancherSession(cle, titre),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["bridge", "agent"] });
    },
  });
}

// L'historique n'est demande que lorsqu'une session est ouverte : chaque
// lecture active la session cote agent, ce qui coute un aller-retour.
export function useHistoriqueSession(cle: string | null) {
  return useQuery({
    queryKey: ["bridge", "agent", "historique", cle],
    queryFn: () => bridgeClient.historiqueSession(cle as string),
    enabled: Boolean(cle),
    staleTime: 60_000,
  });
}

export function useRenommerSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ cle, titre }: { cle: string; titre: string }) =>
      bridgeClient.renommerSession(cle, titre),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["bridge", "agent"] });
    },
  });
}

export function useBasculerToolset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ nom, actif }: { nom: string; actif: boolean }) =>
      bridgeClient.basculerToolset(nom, actif),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["bridge", "agent"] });
    },
  });
}

// Les decisions arrivent pendant un tour de conversation : on rafraichit
// regulierement, mais sans agressivite — c'est une lecture en memoire.
export function useAgentPermissions() {
  return useQuery({
    queryKey: ["bridge", "agent", "permissions"],
    queryFn: bridgeClient.permissions,
    refetchInterval: 15_000,
  });
}

// Les routines de l'agent et le briefing (items 25-26). Le ticker passe
// une fois par minute : relire plus souvent ne montrerait rien de neuf.
export function useRoutines() {
  return useQuery({
    queryKey: ["bridge", "agent", "routines"],
    queryFn: bridgeClient.routines,
    refetchInterval: 30_000,
  });
}

export function useBriefing() {
  return useQuery({
    queryKey: ["bridge", "agent", "briefing"],
    queryFn: bridgeClient.briefing,
    refetchInterval: 60_000,
  });
}

export function useGesteRoutine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (
      g:
        | { geste: "creer"; nom: string; horaire: string; consigne: string }
        | { geste: "briefing"; heure: string }
        | { geste: "approuver" | "suspendre" | "reprendre" | "lancer" | "supprimer"; id: string },
    ) => {
      if (g.geste === "creer") return bridgeClient.creerRoutine(g.nom, g.horaire, g.consigne);
      if (g.geste === "briefing") return bridgeClient.creerBriefing(g.heure);
      if (g.geste === "supprimer") return bridgeClient.supprimerRoutine(g.id);
      return bridgeClient.gesteRoutine(g.id, g.geste);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["bridge", "agent", "routines"] });
    },
  });
}

// Les boucles d'outils reperees (item 27) : meme rythme que les
// permissions, meme nature — une lecture en memoire du backend.
export function useAgentBoucles() {
  return useQuery({
    queryKey: ["bridge", "agent", "boucles"],
    queryFn: bridgeClient.boucles,
    refetchInterval: 15_000,
  });
}

// Le catalogue de Skills du hub. Les trois coupent le
// `refetchInterval: 10_000` global, et
// `staleTime` seul n'y aurait pas suffi — mesure au navigateur : les deux
// routes repartaient toutes les dix secondes malgre `staleTime: Infinity`,
// parce que `staleTime` ne desarme pas un intervalle.
//
// Ce n'etait pas un detail : `catalogue`, `recherche` et `detail` passent
// par le hub DISTANT, et chaque appel fait reecrire a l'agent son index de
// 705 Ko. Repoller une liste qui ne peut pas changer avant le redemarrage
// du gateway aurait coute cela toutes les dix secondes, pour la meme
// reponse — en laissant croire qu'elle est vivante.
const SANS_POLLING = { refetchInterval: false as const, staleTime: Infinity };

export function useSkillsCatalogue(page: number) {
  return useQuery({
    queryKey: ["bridge", "agent", "skills", "catalogue", page],
    queryFn: () => bridgeClient.skillsCatalogue(page),
    ...SANS_POLLING,
  });
}

export function useSkillsRecherche(q: string) {
  return useQuery({
    queryKey: ["bridge", "agent", "skills", "recherche", q],
    queryFn: () => bridgeClient.skillsRecherche(q),
    enabled: q.trim().length > 0,
    ...SANS_POLLING,
  });
}

export function useSkillDetail(nom: string) {
  return useQuery({
    queryKey: ["bridge", "agent", "skills", "detail", nom],
    queryFn: () => bridgeClient.skillDetail(nom),
    enabled: nom.trim().length > 0,
    ...SANS_POLLING,
  });
}

export function useRefreshBridgeCapabilities() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: bridgeClient.refresh,
    onSuccess: (data) => {
      qc.setQueryData(["bridge", "capabilities"], data);
    },
  });
}

// ── Memory ───────────────────────────────────────────
export function useMemorySearch(q: string, options: OptionsRecherche = {}) {
  return useQuery<ReponseRecherche>({
    queryKey: ["memory", "search", q, options],
    queryFn: () => memoryClient.search(q, options),
    enabled: q.trim().length > 0,
  });
}
// ── Knowledge (2026-10-16) ───────────────────────────
export function useKnowledgeEtat() {
  return useQuery<EtatKnowledge>({
    queryKey: ["knowledge", "etat"], queryFn: knowledgeClient.etat,
    // Un job en cours se suit ; au repos, pas de sondage serré.
    refetchInterval: (q) => (q.state.data?.job_courant ? 1500 : 30_000),
  });
}
export function useKnowledgeSante() {
  return useQuery<SanteKnowledge>({ queryKey: ["knowledge", "sante"], queryFn: knowledgeClient.sante });
}
export function useKnowledgeActivite(famille?: string) {
  return useQuery({ queryKey: ["knowledge", "activite", famille ?? ""],
                    queryFn: () => knowledgeClient.activite(150, famille) });
}
export function useKnowledgeConflits() {
  return useQuery({ queryKey: ["knowledge", "conflits"], queryFn: knowledgeClient.conflits });
}
export function useKnowledgeAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onSettled: () => qc.invalidateQueries({ queryKey: ["knowledge"] }),
  });
}
export function useProvenanceNoeud(nodeId: string | null) {
  return useQuery<ProvenanceNoeud>({
    queryKey: ["knowledge", "provenance", nodeId], enabled: !!nodeId,
    queryFn: () => knowledgeClient.provenance(nodeId as string),
  });
}
export function useKnowledgeGraph(node_id?: string) {
  return useQuery<KnowledgeGraph>({
    queryKey: ["memory", "graph", node_id],
    queryFn: () => (node_id ? memoryClient.graph(node_id, 3) : memoryClient.galaxie()),
    // Filet sous le suivi en direct (`graphe-vivant.ts`) : une source sans
    // événement (note modifiée à la main dans un coffre) finit par apparaître.
    refetchInterval: 5 * 60_000,
  });
}
export function useExperiences() {
  return useQuery<Experience[]>({ queryKey: ["memory", "experiences"], queryFn: memoryClient.experiences });
}
export function useMemoryStatistics() {
  return useQuery({ queryKey: ["memory", "statistics"], queryFn: memoryClient.statistics });
}
/** Le chemin episodique (EchoAgent), avec la provenance de chaque entree —
 *  ce qu'il faut pour reperer ce qui est en quarantaine (G-10). */
export function useMemoryList() {
  return useQuery<EpisodicMemoryRecord[]>({ queryKey: ["memory", "list"], queryFn: memoryClient.list });
}
/** Niveau permanent uniquement (§12) — hors tout projet, distinct de
 *  `useMemoryList` qui mélange les entrées de tous les projets. */
/** Mémoire du workspace lié, par nature (§12) — 2026-09-27. */
export function useMemoireProjet(projectId: string | null) {
  return useQuery({
    queryKey: ["memory", "project", projectId],
    queryFn: () => memoireProjetClient.get(projectId as string),
    enabled: !!projectId,
  });
}
export function useMemoryPermanent() {
  return useQuery<EpisodicMemoryRecord[]>({ queryKey: ["memory", "permanent"], queryFn: memoryClient.permanent });
}
/** Lot F, item 39 — la mémoire que Hermes Agent tient lui-même. */
export function useMemoireAgent() {
  return useQuery({ queryKey: ["memory", "agent"], queryFn: memoryClient.agent });
}
/** Lot F — modifier, marquer obsolète, vérifier, oublier : toute action du
 *  cycle de vie invalide l'ensemble des vues mémoire, qui la montrent toutes. */
/** La quarantaine rangée par groupe, avec une proposition motivée pour chacun. */
export function useMemoryGroupes() {
  return useQuery({ queryKey: ["memory", "groupes"], queryFn: memoryClient.groupes });
}
export function useMemoryCycle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["memory"] }); },
  });
}
export function useMemoryPromote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, promuPar }: { id: string; promuPar: string }) =>
      memoryClient.promote(id, promuPar),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["memory", "list"] });
    },
  });
}

/** L'inventaire des 81 compétences réellement installées de Hermes Agent
 *  (`GET /skills/agent`) — même clé de cache que le Skills Center, pour ne
 *  pas refaire la même requête deux fois si les deux sont montés. Sert de
 *  base aux commandes slash de l'Assistant (`skillsToSlashCommands`), qui
 *  ne les exposait jamais avant : seules les 5 commandes de conversation
 *  l'étaient. */
export function useAgentSkills() {
  return useQuery({
    queryKey: ["skills", "agent"],
    queryFn: () => skillsClient.agentSkills(),
    staleTime: 60_000,
  });
}

// ── Tools ────────────────────────────────────────────
export function useTools() {
  return useQuery<ToolDefinition[]>({ queryKey: ["tools"], queryFn: toolsClient.list });
}
/** Les outils que l'agent peut vraiment appeler (HOS-187).
 *
 *  `useTools` rend le registre declare, dont `POST /tools/execute` refuse
 *  chaque entree faute d'executeur. Celui-ci rend la surface MCP, qui est
 *  celle qu'une mission emprunte. */
export function useAgentTools() {
  return useQuery({ queryKey: ["tools", "agent"], queryFn: toolsClient.agent });
}

export function useToolsHealth() {
  // Aggregate, not a per-tool list — see ToolHealthSummary.
  return useQuery<ToolHealthSummary>({
    queryKey: ["tools", "health"],
    queryFn: toolsClient.health,
  });
}
export function useMCPServers() {
  return useQuery<MCPServer[]>({ queryKey: ["tools", "mcp"], queryFn: toolsClient.mcpServers });
}

// ── Governance ───────────────────────────────────────
/** La file d'AEGIS — celle qui garde les actions reelles (G-36).
 *  Voir `ApprobationAegis` : le cockpit lisait la file de `backend/policy/`,
 *  qui n'a aucun producteur, et annoncait « vide » par construction. */
export const CLE_APPROBATIONS_AEGIS = ["approbations-aegis"] as const;
const CLE_ATTENTE = ["attente"];
/** Tout ce qui attend l'opérateur, la même liste que le téléphone. Une demande d'Aegis expire en 15 min : 30 s de retard
 *  au plus. */
export function useAttente() {
  return useQuery({ queryKey: CLE_ATTENTE, queryFn: attenteClient.lire, refetchInterval: 30_000, retry: false });
}
export function useApprovals() {
  return useQuery<ApprobationAegis[]>({
    queryKey: CLE_APPROBATIONS_AEGIS,
    queryFn: governanceClient.approvals,
    // Court : une approbation expire en quinze minutes, et une file
    // perimee a l'ecran vaut une file vide.
    refetchInterval: 15_000,
  });
}
/** Après une décision, la file et ce qu'elle débloque.
 *
 *  Les deux mutations invalidaient `["approvals"]`, une clé que plus rien
 *  ne lit depuis G-36 : la demande décidée restait affichée « en attente »
 *  jusqu'au sondage suivant, quinze secondes plus tard, et invitait à
 *  cliquer une seconde fois. L'exécution qui attendait l'accord change de
 *  phase au même instant ; le Cockpit et la vue d'exécution la relisent. */
function apresDecisionAegis(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: CLE_ATTENTE });
  qc.invalidateQueries({ queryKey: CLE_APPROBATIONS_AEGIS });
  qc.invalidateQueries({ queryKey: CLE_COCKPIT });
  qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS] });
}
export function useApproveAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: string }) => governanceClient.approve(id),
    onSuccess: () => apresDecisionAegis(qc),
  });
}
export function useRejectAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: string }) => governanceClient.reject(id),
    onSuccess: () => apresDecisionAegis(qc),
  });
}
/** Le journal du §18 — le seul qui porte de vraies ecritures (G-37).
 *  Voir `governanceClient.journal` : `/audit` rendait un anneau en memoire
 *  vide par construction. */
/** §9.3 Lot D, item 20 — ce que l'opérateur a jugé des réponses reçues. */
export function useAvisStatistiques() {
  return useQuery({
    queryKey: ["conversation", "avis", "statistiques"],
    queryFn: () => conversationClient.avisStatistiques(),
  });
}
export function useAuditLog(params?: Record<string, string>) {
  return useQuery<EntreeJournal[]>({
    queryKey: ["journal", params],
    queryFn: () => governanceClient.journal(params),
  });
}

// ── Execution ────────────────────────────────────────
export function useExecutions() {
  return useQuery<ExecutionSummary[]>({
    queryKey: ["executions"],
    queryFn: executionClient.list,
    // Real activity now arrives here as Missions run (HOS-069) — poll while
    // any task is genuinely in flight, matching the pattern already used
    // for Autonomous/Mission timelines.
    refetchInterval: 5_000,
  });
}
export function useExecutionAction(id: string) {
  const qc = useQueryClient();
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["executions"] });
    qc.invalidateQueries({ queryKey: ["executions", id] });
  };
  return {
    pause: useMutation({ mutationFn: () => executionClient.pause(id), onSuccess: invalidate }),
    resume: useMutation({ mutationFn: () => executionClient.resume(id), onSuccess: invalidate }),
    cancel: useMutation({ mutationFn: () => executionClient.cancel(id), onSuccess: invalidate }),
  };
}

// ── Events ───────────────────────────────────────────

// ── Evolution (R-001) ───────────────────────────────────────────────

export function useEvolutionProposals(status?: string) {
  return useQuery({
    queryKey: ["evolution", "proposals", status ?? "all"],
    queryFn: () => evolutionClient.proposals(status),
    refetchInterval: 15_000,
  });
}

export function useEvolutionReports(limit = 10) {
  return useQuery({
    queryKey: ["evolution", "reports", limit],
    queryFn: () => evolutionClient.reports(limit),
    refetchInterval: 30_000,
  });
}

// ── Security & System (RC3) ─────────────────────────────────────────

export function useSecurityStatus() {
  return useQuery({
    queryKey: ["security", "status"],
    queryFn: () => securityClient.status(),
    refetchInterval: 10_000,
  });
}

export function useSecurityThreats(limit = 50) {
  return useQuery({
    queryKey: ["security", "threats", limit],
    queryFn: () => securityClient.threats(limit),
    refetchInterval: 15_000,
  });
}

/** Les politiques de `SecurityEngine` (G-39). L'ecran les affichait en
 *  dur — six lignes inventees, `tool.exec: allow (Safety First)` et
 *  consorts — alors que le moteur en sert zero. */
export function useSecurityPolicies() {
  return useQuery<PolitiqueSecurite[]>({
    queryKey: ["security", "policies"],
    queryFn: securityClient.policies,
  });
}

/** Score de confiance mesuré d'un agent précis — un appel par agent, la
 *  route ne rend pas de liste. `enabled` évite d'interroger un id vide
 *  pendant qu'`useAgents` charge encore. */
export function useSecurityTrust(agentId: string | null) {
  return useQuery({
    queryKey: ["security", "trust", agentId],
    queryFn: () => securityClient.trust(agentId as string),
    enabled: !!agentId,
  });
}

/** Le niveau d'autonomie en vigueur (§17.5).
 *
 * Pas de `refetchInterval` : contrairement aux menaces ou aux événements,
 * ce réglage ne change que si quelqu'un le change. L'interroger en boucle
 * ferait clignoter un réglage de sécurité sans jamais rien apprendre. */
export function useAutonomy() {
  return useQuery({
    queryKey: ["security", "autonomy"],
    queryFn: () => securityClient.autonomy(),
  });
}

/** Changer le niveau, ou revenir à celui de `config/security.yaml`.
 *
 * Le cache est invalidé sur la réponse du serveur plutôt que mis à jour
 * de façon optimiste : afficher un niveau que le moteur n'aurait pas
 * accepté ferait croire à une permission qui n'existe pas. */
export function useSetAutonomy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (level: string | null) =>
      level === null ? securityClient.resetAutonomy() : securityClient.setAutonomy(level),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["security"] });
    },
  });
}

export function useSubsystemHealth() {
  return useQuery({
    queryKey: ["system", "subsystem-health"],
    queryFn: () => subsystemClient.health(),
    refetchInterval: 10_000,
  });
}

export function useSubsystemStatistics() {
  return useQuery({
    queryKey: ["system", "subsystem-statistics"],
    queryFn: () => subsystemClient.statistics(),
    refetchInterval: 15_000,
  });
}

// ── Model Intelligence (HOS-060) ──────────────────────────

export function useModelIntelligence() {
  return useQuery({
    queryKey: ["models", "intelligence"],
    queryFn: () => modelIntelligenceClient.models(),
    refetchInterval: 20_000,
  });
}

/** Modèles sous-performants détectés par ModelEvolutionAdapter — calculé
 *  uniquement sur des exécutions réelles, jamais sur un benchmark simulé.
 *  Pas de refetchInterval : le seuil ne bouge qu'à la demande. */
export function useModelEvolution(threshold = 0.7) {
  return useQuery({
    queryKey: ["models", "evolution", threshold],
    queryFn: () => modelIntelligenceClient.evolution(threshold),
  });
}

/** OpenRouter cloud escalation status (HOS-066C) — cheap (reads a cache,
 *  never itself spends quota), so a short poll is fine. */
export function useCloudStatus() {
  return useQuery({
    queryKey: ["models", "cloud-status"],
    queryFn: () => modelIntelligenceClient.cloudStatus(),
    refetchInterval: 30_000,
  });
}

// ── Workspace / Verification / Monitoring (P-001) ─────────
// Ces API existaient toutes ; aucun écran ne les atteignait.

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspace", "list"],
    queryFn: () => workspaceClient.list(),
    refetchInterval: 10_000,
  });
}

export function useWorkspaceAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: {
      id: string;
      action: "lock" | "release" | "remove";
    }) => workspaceClient[action](id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspace"] }),
  });
}

// ── Projects & Git ───────────────────────────────────────
/** Les projets à proposer : sans ceux des bancs et des essais, sauf réglage contraire. `essais` les rend tous, pour
 *  retrouver un projet déjà lié. */
export function useProjects({ essais = false }: { essais?: boolean } = {}) {
  const voulus = usePreferences((p) => p.projetsEssai) || essais;
  return useQuery({ queryKey: ["projects"], queryFn: projectsClient.list,
    select: useCallback((l: ProjectDTO[]) => (voulus ? l : l.filter((p) => !estEssai(p))), [voulus]) });
}
export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: projectsClient.create,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
}
export function useRemoveProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: projectsClient.remove,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
}
export function useUpdateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof projectsClient.update>[1] }) =>
      projectsClient.update(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
}
/** Really probes root_path on disk (exists/is-dir/readable/writable) and
 *  persists the result — the only way a Project's root starts granting
 *  filesystem access via Aegis's dynamic whitelist. */
export function useValidateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => projectsClient.validate(id),
    // Le statut git d'un projet non validé est refusé (403, Aegis) : sans
    // cette relecture, l'erreur d'avant validation restait affichée après.
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: ["git"] });
    },
  });
}
/** Read-only directory listing for the "add a workspace" folder picker
 *  (GET /filesystem/browse) — not Aegis-gated, directories only, never
 *  file contents. `enabled: false` by default since this is invoked on
 *  demand (a click), not on mount. */
export function useFilesystemBrowse(path: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["filesystem", "browse", path ?? ""],
    queryFn: () => filesystemBrowseClient.browse(path),
    enabled,
    retry: false,
  });
}
/** Real `git status` on the project's root_path — silently disabled
 *  (`enabled: !!repoPath`) rather than firing on an empty path, and
 *  `retry: false` because a 400 ("not a repository") is a legitimate,
 *  non-transient answer, not a flake to retry into a success. */
export function useGitStatus(
  repoPath: string | null | undefined, projectId?: string | null,
) {
  return useQuery({
    queryKey: ["git", "status", repoPath, projectId],
    queryFn: () => gitClient.status(repoPath as string, projectId ?? undefined),
    enabled: !!repoPath,
    retry: false,
  });
}
/** Les derniers commits, les branches et le diff du dossier lié — trois
 *  routes (`/git/log`, `/git/branches`, `/git/diff`) écrites et testées
 *  côté backend, que rien n'appelait (inventaire des orphelins). */
export function useGitLog(repoPath: string | null | undefined, projectId?: string | null) {
  return useQuery({
    queryKey: ["git", "log", repoPath, projectId],
    queryFn: () => gitClient.log(repoPath as string, projectId ?? undefined),
    enabled: !!repoPath,
    retry: false,
  });
}
export function useGitBranches(repoPath: string | null | undefined, projectId?: string | null) {
  return useQuery({
    queryKey: ["git", "branches", repoPath, projectId],
    queryFn: () => gitClient.branches(repoPath as string, projectId ?? undefined),
    enabled: !!repoPath,
    retry: false,
  });
}
export function useGitDiff(repoPath: string | null | undefined, projectId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["git", "diff", repoPath, projectId],
    queryFn: () => gitClient.diff(repoPath as string, projectId ?? undefined),
    enabled: enabled && !!repoPath,
    retry: false,
  });
}
/** Annule un commit par un commit inverse (2026-09-27) — ce que l'agent a
 *  committé se défait sans réécrire l'historique. */
export function useGitRevert(repoPath: string | null | undefined, projectId?: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: gitClient.revert,
    onSuccess: () => {
      for (const k of ["status", "log", "diff"]) qc.invalidateQueries({ queryKey: ["git", k, repoPath, projectId] });
    },
  });
}
export function useCreatePullRequest() {
  return useMutation({ mutationFn: gitClient.createPullRequest });
}
/** Commit/push d'un dossier local déjà sous Git — le cas "je travaille en
 *  local et je pousse sur le remote" (par opposition à la PR, qui suppose
 *  un flux de revue). Invalide le statut git du même dossier après coup :
 *  un commit change `dirty`/`staged`, un push change `ahead`. */
export function useGitCommit(repoPath: string | null | undefined, projectId?: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: gitClient.commit,
    onSuccess: () => {
      for (const k of ["status", "log", "diff"]) qc.invalidateQueries({ queryKey: ["git", k, repoPath, projectId] });
    },
  });
}
export function useGitPush(repoPath: string | null | undefined, projectId?: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: gitClient.push,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["git", "status", repoPath, projectId] }),
  });
}
/** Le vrai dialogue du système plutôt que la liste de sous-dossiers — le
 *  backend tourne sur la même machine que le navigateur : portail XDG sous
 *  Omarchy, `FolderBrowserDialog` sous Windows. Peut rester en attente
 *  plusieurs minutes, le temps que l'opérateur choisisse. */
export function usePickFolder() {
  return useMutation({ mutationFn: filesystemBrowseClient.pickFolder });
}
/** Binds/unbinds a conversation session's active workspace
 *  (POST /conversation/{id}/project). Invalidates the session's own
 *  context query so anything reading active_project_id picks up the
 *  change immediately. */
/** The agent's own slash commands for this conversation (HOS-138 bis) —
 *  `[]` until the ACP session has actually opened (first message sent),
 *  never an error before then. Disabled without a sessionId so a fresh
 *  Assistant tab doesn't fire a request for nothing to bind to. */
export function useConversationCommands(sessionId: string | undefined) {
  return useQuery({
    queryKey: ["conversation", "commands", sessionId],
    queryFn: () => conversationClient.commands(sessionId as string),
    enabled: Boolean(sessionId),
    staleTime: 5_000,
  });
}

export function useVerificationRunners() {
  return useQuery({
    queryKey: ["verification", "runners"],
    queryFn: () => verificationClient.runners(),
  });
}

export function useRunVerification() {
  return useMutation({
    mutationFn: verificationClient.run,
  });
}

/** Occupation des disques : elle bouge lentement, une lecture par minute
 *  suffit. */
export function useDisques() {
  return useQuery({
    queryKey: ["system", "disks"],
    queryFn: () => systemClient.disks(),
    refetchInterval: 60_000,
  });
}

export function useMonitoringResources() {
  return useQuery({
    queryKey: ["monitoring", "resources"],
    queryFn: () => monitoringClient.resources(),
    refetchInterval: 5_000,
  });
}

export function useRuntimeEventLog(limit = 50) {
  return useQuery({
    queryKey: ["monitoring", "runtime-events", limit],
    queryFn: () => monitoringClient.runtimeEvents(limit),
    refetchInterval: 10_000,
  });
}

export function useRuntimeIntelligence() {
  return useQuery({
    queryKey: ["monitoring", "intelligence"],
    queryFn: () => monitoringClient.intelligenceScores(),
    refetchInterval: 30_000,
  });
}

export function useExecutionStatistics() {
  return useQuery<ExecutionStatistics>({
    queryKey: ["execution", "statistics"],
    queryFn: () => executionClient.statistics(),
    refetchInterval: 10_000,
  });
}

export function useResourceAllocations() {
  return useQuery({
    queryKey: ["monitoring", "allocations"],
    queryFn: () => monitoringClient.allocations(),
    refetchInterval: 10_000,
  });
}

// ── Evolution : actions à effet de bord (P-002) ───────────
// simulate / approve / apply modifient le système. Le Cockpit les expose
// derrière une confirmation explicite (voir components/confirm-action.tsx) ;
// l'autorisation finale reste au backend (Policy / Security / Approval).

export function useEvolutionAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: {
      id: string;
      action: "simulate" | "approve" | "apply";
    }) => evolutionClient[action](id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["evolution"] }),
  });
}

/** Le Studio (HOS-190).
 *
 *  Rafraîchi à la seconde pendant qu'un rendu tourne, à la minute sinon :
 *  la VRAM ne bouge que quand quelque chose travaille, et sonder un
 *  compteur GPU par PowerShell coûte assez pour ne pas le faire pour
 *  rien. */
export function useStudioState() {
  return useQuery({
    queryKey: ["studio", "state"],
    queryFn: studioClient.state,
    refetchInterval: 5000,
  });
}

export function useStudioVram(actif: boolean) {
  return useQuery({
    queryKey: ["studio", "vram"],
    queryFn: studioClient.vram,
    refetchInterval: actif ? 2000 : 30000,
  });
}

/** Les gabarits que le Studio Center sait composer.
 *
 *  Sans `refetchInterval` : la liste ne change qu'au redémarrage du
 *  backend, et la sonder en boucle coûterait sans rien apprendre. */
export function useStudioTemplates() {
  return useQuery({
    queryKey: ["studio", "templates"],
    queryFn: studioClient.templates,
  });
}

/** Synthétiser des répliques avec la voix clonée « Michael » (HOS-196).
 *
 *  Pas d'invalidation de requête au succès : la narration ne touche ni
 *  l'état de ComfyUI ni sa file, seulement la carte pendant l'appel — et
 *  l'appel est synchrone (le corps HTTP n'arrive qu'une fois la synthèse
 *  terminée), donc rien à re-sonder après coup. */
export function useStudioNarrate() {
  return useMutation({
    mutationFn: ({ lignes, dossier, voix }: {
      lignes: { id: string; texte: string }[]; dossier?: string; voix?: string;
    }) => studioClient.narrate(lignes, dossier, voix),
  });
}

/** La table de calibration du decodeur (HOS-210).
 *
 *  Sans `refetchInterval` : elle ne change qu'apres une mesure, et c'est
 *  la mutation qui l'invalide. */
export function useStudioCalibration() {
  return useQuery({
    queryKey: ["studio", "calibration"],
    queryFn: studioClient.calibration,
  });
}

/** Mesurer la tuile d'un plan donne.
 *
 *  Long — un a trois essais de quelques minutes — parce que ce sont de
 *  vrais decodages. Mais bien moins qu'un rendu complet qui echouerait
 *  a la fin, apres toute la diffusion. */
export function useStudioCalibrer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ largeur, hauteur, images, refaire }: {
      largeur: number; hauteur: number; images: number; refaire?: boolean;
    }) => studioClient.calibrer(largeur, hauteur, images, "h3", refaire),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studio", "calibration"] }),
  });
}

/** La file et son dernier rapport. Relue toutes les cinq secondes pendant qu'elle tourne (l'écran y montre le plan
 *  en cours), toutes les quinze sinon : elle peut avoir été lancée du téléphone. */
export function useStudioNight() {
  return useQuery({
    queryKey: ["studio", "night"],
    queryFn: studioClient.night,
    refetchInterval: (q) => (q.state.data?.en_cours ? 5000 : 15000),
  });
}

/** L'aperçu d'un point de reprise — ce que la restauration ferait.
 *
 *  `enabled` sur l'identifiant : l'aperçu ne part que lorsqu'un point de
 *  reprise est réellement ouvert. Il ne mute rien, c'est tout l'intérêt
 *  du contrat §14.1 — montrer la différence avant de l'appliquer. */
export function useApercuCheckpoint(identifiant: string | null) {
  return useQuery({
    queryKey: ["checkpoints", identifiant, "apercu"],
    queryFn: () => checkpointsClient.apercu(identifiant as string),
    enabled: Boolean(identifiant),
  });
}

/** Demander la restauration.
 *
 *  Invalide l'aperçu **et** la vue d'opérations au retour : après une
 *  restauration le workspace a changé, donc l'aperçu affiché décrit un
 *  écart qui n'existe plus. Le laisser à l'écran ferait proposer une
 *  seconde restauration identique. */
export function useRestaurerCheckpoint() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ identifiant, projectId }: {
      identifiant: string; projectId?: string;
    }) => checkpointsClient.restaurer(identifiant, projectId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["checkpoints"] });
      qc.invalidateQueries({ queryKey: ["operations"] });
    },
  });
}

/** F4 (2026-09-28) : une question aux documents indexés — POST /research. */
export function useResearch() {
  return useMutation({ mutationFn: (query: string) => researchClient.ask(query) });
}

export function useIndexerDocuments() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (path: string) => documentsClient.index(path),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["memory", "statistics"] }),
  });
}

// ── Cockpit (2026-10-08) ─────────────────────────────────

export const CLE_COCKPIT = ["cockpit", "overview"] as const;

/** La situation : travail actif, interrompu, en préparation, derniers
 *  résultats et leur qualité. 3 s quand quelque chose travaille, 15 s
 *  sinon — et chaque événement d'exécution l'invalide (`FluxEvenements`),
 *  si bien que le sondage n'est qu'un filet. */
export function useCockpitOverview() {
  return useQuery({
    queryKey: CLE_COCKPIT,
    queryFn: cockpitClient.overview,
    refetchInterval: (q) => ((q.state.data?.travail.actives.length ?? 0) > 0 ? 3_000 : 15_000),
  });
}

// ── Intelligence (journal de décisions, calibration, évolution) ──────
// Lectures seulement : aucun de ces hooks ne déclenche d'inférence ni de
// benchmark. Les gestes (approuver, appliquer…) sont des mutations nommées.

export function useIntelligenceOverview() {
  return useQuery({
    queryKey: ["intelligence", "overview"],
    queryFn: intelligenceClient.overview,
    refetchInterval: 15_000,
  });
}

export function useIntelligenceDecisions(limit = 50) {
  return useQuery({
    queryKey: ["intelligence", "decisions", limit],
    queryFn: () => intelligenceClient.decisions({ limit }),
  });
}

export function useIntelligenceDecision(id: string | null) {
  return useQuery({
    queryKey: ["intelligence", "decision", id],
    queryFn: () => intelligenceClient.decision(id as string),
    enabled: !!id,
  });
}

export function useIntelligenceMeasures(model = "") {
  return useQuery({
    queryKey: ["intelligence", "measures", model],
    queryFn: () => intelligenceClient.measures(model),
  });
}

export function useIntelligenceCapabilities() {
  return useQuery({
    queryKey: ["intelligence", "capabilities"],
    queryFn: () => intelligenceClient.capabilities(false),
    staleTime: 300_000,
  });
}

export function useIntelligenceEvolution() {
  return useQuery({
    queryKey: ["intelligence", "evolution"],
    queryFn: () => intelligenceClient.evolution(),
  });
}

export function useIntelligencePolicy() {
  return useQuery({ queryKey: ["intelligence", "policy"], queryFn: intelligenceClient.policy });
}

export function useIntelligenceShadow() {
  return useQuery({ queryKey: ["intelligence", "shadow"], queryFn: intelligenceClient.shadow });
}

export function useIntelligenceEvolutionAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; action: EvolutionAction; body?: Record<string, unknown> }) =>
      intelligenceClient.evolutionAction(v.id, v.action, v.body),
    onSettled: () => qc.invalidateQueries({ queryKey: ["intelligence"] }),
  });
}

export function useDetectFromRegret() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: intelligenceClient.detectFromRegret,
    onSettled: () => qc.invalidateQueries({ queryKey: ["intelligence"] }),
  });
}

export function useDriftScan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: intelligenceClient.driftScan,
    onSettled: () => qc.invalidateQueries({ queryKey: ["intelligence"] }),
  });
}

export function useDriftAck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; by: string; note?: string }) =>
      intelligenceClient.driftAck(v.id, v.by, v.note),
    onSettled: () => qc.invalidateQueries({ queryKey: ["intelligence"] }),
  });
}

export function useShadowConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: intelligenceClient.shadowConfig,
    onSettled: () => qc.invalidateQueries({ queryKey: ["intelligence", "shadow"] }),
  });
}
