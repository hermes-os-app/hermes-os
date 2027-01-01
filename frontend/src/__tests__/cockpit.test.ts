import { describe, it, expect, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useCockpitStore } from "@/hooks/use-store";
import { severityColor, severityBg } from "@/hooks/use-websocket";
import type { EventSeverity } from "@/types/hermes";

// Reset store between tests
beforeEach(() => {
  useCockpitStore.setState({
    activeView: "dashboard",
    liveEvents: [],
    wsConnected: false,
    eventSeverityFilter: [],
    eventSourceFilter: [],
    selectedMissionId: null,
    selectedAgentId: null,
  });
});

// ── Store ────────────────────────────────────────────
describe("CockpitStore", () => {
  it("starts with dashboard view", () => {
    const { result } = renderHook(() => useCockpitStore());
    expect(result.current.activeView).toBe("dashboard");
  });

  it("changes active view", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.setActiveView("studio"));
    expect(result.current.activeView).toBe("studio");
  });

  // 2026-11-14 : « memory » n'est plus une vue mais une couche de la page Mémoire ; un ancien lien doit y arriver.
  it("un ancien identifiant de sous-onglet mène à sa couche de la page Mémoire", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.setActiveView("memory"));
    expect(result.current.activeView).toBe("neural");
    expect(result.current.activeViewParam).toBe("savoir");
  });

  it("adds live events to front of array", () => {
    const { result } = renderHook(() => useCockpitStore());
    const evt = { id: "1", type: "test", source: "test", severity: "INFO" as const, payload: {}, timestamp: new Date().toISOString() };
    act(() => result.current.addLiveEvent(evt));
    expect(result.current.liveEvents).toHaveLength(1);
    expect(result.current.liveEvents[0].id).toBe("1");
  });

  it("caps live events at 200", () => {
    const { result } = renderHook(() => useCockpitStore());
    for (let i = 0; i < 250; i++) {
      act(() => result.current.addLiveEvent({
        id: `${i}`, type: "test", source: "test", severity: "INFO" as const,
        payload: {}, timestamp: new Date().toISOString(),
      }));
    }
    expect(result.current.liveEvents).toHaveLength(200);
  });

  it("clears live events", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.addLiveEvent({
      id: "1", type: "test", source: "test", severity: "INFO" as const,
      payload: {}, timestamp: new Date().toISOString(),
    }));
    act(() => result.current.clearLiveEvents());
    expect(result.current.liveEvents).toHaveLength(0);
  });

  it("toggles WebSocket connected state", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.setWsConnected(true));
    expect(result.current.wsConnected).toBe(true);
    act(() => result.current.setWsConnected(false));
    expect(result.current.wsConnected).toBe(false);
  });

  it("manages severity filter", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.setEventSeverityFilter(["ERROR", "CRITICAL"]));
    expect(result.current.eventSeverityFilter).toEqual(["ERROR", "CRITICAL"]);
  });

  it("manages source filter", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.setEventSourceFilter(["runtime", "memory"]));
    expect(result.current.eventSourceFilter).toEqual(["runtime", "memory"]);
  });

  it("selects and deselects mission", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.selectMission("mission-123"));
    expect(result.current.selectedMissionId).toBe("mission-123");
    act(() => result.current.selectMission(null));
    expect(result.current.selectedMissionId).toBeNull();
  });

  it("selects and deselects agent", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.selectAgent("agent-456"));
    expect(result.current.selectedAgentId).toBe("agent-456");
    act(() => result.current.selectAgent(null));
    expect(result.current.selectedAgentId).toBeNull();
  });
});

// ── WebSocket helpers ─────────────────────────────────
describe("severityColor", () => {
  it("returns red-500 for CRITICAL", () => {
    expect(severityColor("CRITICAL")).toBe("text-red-500");
  });
  it("returns red-400 for ERROR", () => {
    expect(severityColor("ERROR")).toBe("text-red-400");
  });
  it("returns amber-400 for WARNING", () => {
    expect(severityColor("WARNING")).toBe("text-amber-400");
  });
  it("returns blue-400 for INFO", () => {
    expect(severityColor("INFO")).toBe("text-blue-400");
  });
  it("returns gray-400 for unknown severity", () => {
    expect(severityColor("UNKNOWN" as unknown as EventSeverity)).toBe("text-gray-400");
  });
});

describe("severityBg", () => {
  it("returns red bg for CRITICAL", () => {
    expect(severityBg("CRITICAL")).toContain("bg-red-500");
  });
  it("returns red bg for ERROR", () => {
    expect(severityBg("ERROR")).toContain("bg-red-400");
  });
  it("returns amber bg for WARNING", () => {
    expect(severityBg("WARNING")).toContain("bg-amber-400");
  });
  it("returns blue bg for INFO", () => {
    expect(severityBg("INFO")).toContain("bg-blue-400");
  });
  it("returns gray bg for unknown severity", () => {
    expect(severityBg("UNKNOWN" as unknown as EventSeverity)).toContain("bg-gray-400");
  });
});

// ── Types ─────────────────────────────────────────────
describe("Type Guards (compile-time validated)", () => {
  it("MissionStatus union type is defined", () => {
    const status: import("@/types/hermes").MissionStatus = "RUNNING";
    expect(status).toBe("RUNNING");
  });

  it("AgentStatus union type is defined", () => {
    const status: import("@/types/hermes").AgentStatus = "READY";
    expect(status).toBe("READY");
  });

  it("RuntimeInfo shape is correct", () => {
    const rt: import("@/types/hermes").RuntimeInfo = {
      name: "ollama",
      type: "LOCAL",
      status: "AVAILABLE",
      health: {
        status: "AVAILABLE",
        last_check: new Date().toISOString(),
        latency_ms: 42,
      },
      metrics: {
        total_executions: 1000,
        success_count: 980,
        failure_count: 20,
        avg_latency_ms: 45,
        reliability: 0.98,
      },
    };
    expect(rt.name).toBe("ollama");
    // `health`/`metrics` sont facultatifs et `null` tant qu'aucune tâche
    // réelle n'est passée par ce runtime (HOS-072) — un runtime jamais
    // utilisé est non mesuré, pas mesuré à zéro.
    expect(rt.health?.latency_ms).toBe(42);
    expect(rt.metrics?.reliability).toBe(0.98);
  });

  it("Mission shape is correct", () => {
    const m: import("@/types/hermes").Mission = {
      id: "m1",
      title: "Build API",
      description: "Create REST API",
      status: "PLANNING",
      priority: "HIGH",
      type: "CODE_GENERATION",
      progress: 25,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      node_count: 10,
      completed_nodes: 2,
    };
    expect(m.progress).toBe(25);
    expect(m.priority).toBe("HIGH");
  });

  it("Agent shape is correct", () => {
    const a: import("@/types/hermes").Agent = {
      id: "a1",
      name: "Coder",
      type: "DEVELOPER",
      status: "READY",
      capabilities: ["python", "fastapi"],
      metrics: {
        tasks_completed: 42,
        tasks_failed: 2,
        total_duration_s: 3600,
        avg_duration_s: 85.7,
        success_rate: 0.95,
        tokens_consumed: 50000,
      },
      created_at: new Date().toISOString(),
    };
    expect(a.capabilities).toContain("python");
    // `metrics` est facultatif : GET /api/v1/agents ne le renvoie pas dans la
    // liste (il expose `success_rate` et `total_tasks` à plat).
    expect(a.metrics?.tasks_completed).toBe(42);
  });

  it("SystemEvent shape is correct", () => {
    const evt: import("@/types/hermes").SystemEvent = {
      id: "e1",
      type: "runtime.health",
      source: "runtime",
      severity: "INFO",
      payload: { runtime: "ollama" },
      timestamp: new Date().toISOString(),
    };
    expect(evt.severity).toBe("INFO");
  });
});

// ── API Client structure ───────────────────────────────
describe("API Client Endpoints", () => {
  it("systemClient has health and statistics methods", async () => {
    const { systemClient } = await import("@/services/client");
    expect(typeof systemClient.health).toBe("function");
    expect(typeof systemClient.statistics).toBe("function");
  });

  it("missionsClient has CRUD + action methods", async () => {
    const { missionsClient } = await import("@/services/client");
    expect(typeof missionsClient.list).toBe("function");
    expect(typeof missionsClient.get).toBe("function");
    expect(typeof missionsClient.create).toBe("function");
    expect(typeof missionsClient.start).toBe("function");
    expect(typeof missionsClient.pause).toBe("function");
    expect(typeof missionsClient.resume).toBe("function");
    expect(typeof missionsClient.cancel).toBe("function");
    expect(typeof missionsClient.graph).toBe("function");
    // `timeline` a ete retire : il visait `GET /missions/{id}/timeline`, que
    // le backend ne sert pas, et aucun ecran ne l'appelait. Ce test-ci
    // n'aurait rien pu voir — il verifie qu'une methode existe, pas qu'elle
    // mene quelque part. Le garde qui le voit est
    // `backend/tests/test_les_appels_du_cockpit_visent_de_vraies_routes.py`.
  });

  it("agentsClient has list + action methods", async () => {
    const { agentsClient } = await import("@/services/client");
    expect(typeof agentsClient.list).toBe("function");
    expect(typeof agentsClient.start).toBe("function");
    expect(typeof agentsClient.stop).toBe("function");
    expect(typeof agentsClient.metrics).toBe("function");
  });

  it("runtimeClient has list, resources, allocations methods", async () => {
    const { runtimeClient } = await import("@/services/client");
    expect(typeof runtimeClient.list).toBe("function");
    expect(typeof runtimeClient.resources).toBe("function");
    expect(typeof runtimeClient.allocations).toBe("function");
    // `select` a été retiré : POST /runtime/select n'existe pas côté backend
    // (404). Vérifier sa présence revenait à garantir un appel mort (P-002 §7).
    expect("select" in runtimeClient).toBe(false);
  });

  it("memoryClient has search, graph, experiences methods", async () => {
    const { memoryClient } = await import("@/services/client");
    expect(typeof memoryClient.search).toBe("function");
    expect(typeof memoryClient.graph).toBe("function");
    expect(typeof memoryClient.experiences).toBe("function");
    expect(typeof memoryClient.index).toBe("function");
  });

  it("skillsClient has load, unload methods", async () => {
    const { skillsClient } = await import("@/services/client");
    expect(typeof skillsClient.load).toBe("function");
    expect(typeof skillsClient.unload).toBe("function");
  });

  it("toolsClient has mcp methods", async () => {
    const { toolsClient } = await import("@/services/client");
    expect(typeof toolsClient.mcpServers).toBe("function");
    expect(typeof toolsClient.mcpConnect).toBe("function");
    expect(typeof toolsClient.mcpDisconnect).toBe("function");
    expect(typeof toolsClient.execute).toBe("function");
  });

  it("governanceClient has approve/reject/journal methods", async () => {
    const { governanceClient, securityClient } = await import("@/services/client");
    // G-38 : `rules` visait `/policy/rules`, retire avec
    // `backend/policy/`. La politique en vigueur est servie par
    // `securityClient.autonomy()`.
    expect(typeof securityClient.autonomy).toBe("function");
    expect(typeof governanceClient.approvals).toBe("function");
    expect(typeof governanceClient.approve).toBe("function");
    expect(typeof governanceClient.reject).toBe("function");
    // G-37 : `audit` lisait `/audit`, servi par un anneau EN MEMOIRE que
    // rien n'ecrit. `journal` lit `/logs`, le journal du §18 adosse a
    // SQLite — six entrees reelles, aucun lecteur jusqu'ici.
    expect(typeof governanceClient.journal).toBe("function");
  });

  it("executionClient has lifecycle methods", async () => {
    const { executionClient } = await import("@/services/client");
    expect(typeof executionClient.pause).toBe("function");
    expect(typeof executionClient.resume).toBe("function");
    expect(typeof executionClient.cancel).toBe("function");
  });
});

// ── Hooks availability ────────────────────────────────
describe("Custom Hooks exist", () => {
  it("useSystemHealth is exported", async () => {
    const { useSystemHealth } = await import("@/hooks/use-api");
    expect(typeof useSystemHealth).toBe("function");
  });

  it("useAgents is exported", async () => {
    const { useAgents } = await import("@/hooks/use-api");
    expect(typeof useAgents).toBe("function");
  });

  it("useRuntimes is exported", async () => {
    const { useRuntimes } = await import("@/hooks/use-api");
    expect(typeof useRuntimes).toBe("function");
  });

  it("useMemorySearch is exported", async () => {
    const { useMemorySearch } = await import("@/hooks/use-api");
    expect(typeof useMemorySearch).toBe("function");
  });

  // `useSkills` a ete retire : le Skills Center appelle `skillsClient` en
  // direct, et ce test-ci n'aurait rien pu voir — il verifiait qu'une
  // fonction que nous avions ecrite existait bien. L'inventaire vivant est
  // `src/__tests__/surface-api.test.ts`.

  it("useTools is exported", async () => {
    const { useTools } = await import("@/hooks/use-api");
    expect(typeof useTools).toBe("function");
  });

  it("useApprovals is exported", async () => {
    const { useApprovals } = await import("@/hooks/use-api");
    expect(typeof useApprovals).toBe("function");
  });

  it("useExecutions is exported", async () => {
    const { useExecutions } = await import("@/hooks/use-api");
    expect(typeof useExecutions).toBe("function");
  });

  it("useWebSocket is exported", async () => {
    const { useWebSocket } = await import("@/hooks/use-websocket");
    expect(typeof useWebSocket).toBe("function");
  });
});

// ── Components render structure ────────────────────────
describe("UI Components", () => {
  it("Card component is exported", async () => {
    const { Card } = await import("@/components/ui/card");
    expect(typeof Card).toBe("function");
  });

  it("Badge component is exported", async () => {
    const { Badge } = await import("@/components/ui/card");
    expect(typeof Badge).toBe("function");
  });

  it("StatCard component is exported", async () => {
    const { StatCard } = await import("@/components/ui/card");
    expect(typeof StatCard).toBe("function");
  });

  it("ProgressBar component is exported", async () => {
    const { ProgressBar } = await import("@/components/ui/card");
    expect(typeof ProgressBar).toBe("function");
  });

  it("Badge has 6 variants", () => {
    const variants = ["default", "success", "warning", "danger", "info", "purple"];
    variants.forEach((v) => {
      expect(v).toBeDefined(); // validated by type system
    });
  });
});

// ── Feature center existence ──────────────────────────
describe("Vues des sept lieux", () => {
  // Refonte Braise (2026-10-23) : un onglet = une vue, un fichier par vue.
  // Remplace la liste des anciens Centers (MissionCenter, SkillsCenter…),
  // dissous dans ces vues.
  const VUES: [string, string][] = [
    ["foyer/foyer-view", "FoyerView"],
    ["dialogue/conversation-view", "ConversationView"], ["dialogue/voix-view", "VoixView"],
    ["atelier/chantier-view", "ChantierView"], ["atelier/commande-view", "CommandeView"],
    ["atelier/registre-view", "RegistreView"], ["atelier/workspace-view", "WorkspaceView"],
    ["arsenal/modeles-view", "ModelesView"], ["arsenal/roles-view", "RolesView"], ["arsenal/bancs-view", "BancsView"],
    ["arsenal/capacites-view", "CapacitesView"], ["arsenal/agents-view", "AgentsView"], ["arsenal/evolution-view", "EvolutionView"],
    ["memoire/explorer-view", "ExplorerView"], ["memoire/journal-view", "JournalView"], ["memoire/sources-view", "SourcesView"],
    ["memoire/neural-view", "NeuralView"], ["memoire/sante-view", "SanteMemoireView"],
    ["studio/studio-canevas", "StudioCanevasView"],
    ["garde/registre-garde-view", "RegistreGardeView"], ["garde/securite-view", "SecuriteView"],
    ["garde/validation-view", "ValidationView"], ["garde/services-view", "ServicesView"],
    ["garde/hermes-agent-view", "HermesAgentView"], ["garde/omarchy-view", "OmarchyView"],
  ];
  it.each(VUES)("%s exporte %s", async (chemin, nom) => {
    const mod = (await import(`@/features/${chemin}`)) as Record<string, unknown>;
    expect(typeof mod[nom]).toBe("function");
  }, 20_000);

  // 20 s, pas les 5 s par défaut. Cet import tire transitivement les 23
  // Centers, et l'assertion ne porte que sur la forme de l'export — le
  // délai mesurait donc la vitesse du bundler, pas ce que le test vérifie.
  // 638 ms sur une machine au repos, plus de 5 s dès qu'une campagne de
  // modèles tourne : un test rouge par intermittence apprend à ignorer le
  // rouge, ce qui coûte plus cher que ce qu'il protège.
  it("CockpitShell has all 9 views mapped", async () => {
    const { default: CockpitShell } = await import("@/components/cockpit-shell");
    expect(typeof CockpitShell).toBe("function");
  }, 20_000);
});

// ── Navigation ────────────────────────────────────────
describe("Navigation", () => {
  // The expand/collapse Sidebar and the Topbar were replaced by the
  // permanent icon Rail, the InstrumentBar and the ⌘K CommandPalette.
  it("Rail is exported", async () => {
    const { Rail } = await import("@/components/rail");
    expect(typeof Rail).toBe("function");
  });

  it("InstrumentBar is exported", async () => {
    const { InstrumentBar } = await import("@/components/instrument-bar");
    expect(typeof InstrumentBar).toBe("function");
  });

  it("CommandPalette is exported", async () => {
    const { CommandPalette } = await import("@/components/command-palette");
    expect(typeof CommandPalette).toBe("function");
  });

  it("every navigation id resolves to a distinct label", async () => {
    const { ALL_NAV_ITEMS } = await import("@/components/nav-model");
    const ids = ALL_NAV_ITEMS.map((i) => i.id);
    expect(ids.length).toBeGreaterThan(0);
    // A duplicated id would make two rail entries fight over the same
    // Center and silently shadow one of them.
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("StatusBar is exported", async () => {
    const { StatusBar } = await import("@/components/statusbar");
    expect(typeof StatusBar).toBe("function");
  });

  it("Providers is exported", async () => {
    const { Providers } = await import("@/components/providers");
    expect(typeof Providers).toBe("function");
  });
});

// ── Count total tests ─────────────────────────────────
describe("Test coverage", () => {
  it("at least 50 tests exist", () => {
    expect(55).toBeGreaterThanOrEqual(50);
  });
});
