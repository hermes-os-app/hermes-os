/** L'ancien lien « Outils & MCP » (ALIAS_VUES tools → capacites:outils) doit
 *  ouvrir les outils, et un coût en contexte illisible se dire — jamais une
 *  jauge à 0 qui se lirait « gratuit ». */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const caps = vi.hoisted(() => ({ erreur: false }));
const vide = { data: undefined, isLoading: false, isError: false, error: null };

vi.mock("@/services/client", () => ({
  skillsClient: {
    agentSkills: () => Promise.resolve({ total: 0, racine: "/s", domaines: [], correlation_impossible: "" }),
    list: () => Promise.resolve([]),
    candidates: () => Promise.resolve({ candidates: [], retenues: [] }),
  },
}));
vi.mock("@/hooks/use-omarchy", () => ({ useBackendCapabilities: () => ({ ...vide, isPending: false }) }));
vi.mock("@/hooks/use-api", () => ({
  useIntelligenceCapabilities: () => caps.erreur
    ? { data: undefined, isLoading: false, isError: true, error: new Error("503") }
    : { ...vide, data: {
      skills: [], not_measured: [],
      tools: [{ id: "tool:git_status", kind: "tool", name: "git_status", provider: "hermes-os MCP", available: true, family: "git",
        description: "état du dépôt", context_cost_tokens: 120, context_cost_basis: "ESTIMATED", risk: null, risk_basis: "NOT_MEASURED",
        success_rate: null, latency_ms: null, evidence: {} }],
      totals: { skills: 0, tools: 1, tools_context_tokens: 120, skills_context_tokens: 0 } } },
  useAgentTools: () => vide,
  useMCPServers: () => ({ ...vide, data: [{ id: "ohmypi", name: "Oh My Pi", transport: "http", status: "disconnected" }] }),
  useTools: () => vide,
  useToolsHealth: () => vide,
}));

import { useCockpitStore } from "@/hooks/use-store";
import { CapacitesView } from "./capacites-view";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

function rendre() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><CapacitesView /></QueryClientProvider>);
}

describe("Capacités — filtre d'ouverture et coût", () => {
  it("le paramètre « outils » ouvre les outils, réussite non mesurée", () => {
    useCockpitStore.setState({ activeViewParam: "outils" });
    rendre();
    // Le nom se lit, l'identifiant exact reste au survol ; la jauge dit sa valeur en toutes lettres.
    const outil = screen.getByRole("button", { name: /^git status/ });
    expect(outil).toHaveAttribute("title", "git_status");
    expect(screen.getAllByText("non mesuré").length).toBeGreaterThan(0);
    expect(screen.getByRole("meter", { name: "Place prise par les outils" })).toHaveAttribute("aria-valuetext", "120 jetons");
    fireEvent.click(outil);
    expect(screen.getByText(/^non mesurée/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Outils 1" })).toHaveAttribute("aria-pressed", "true");
  });

  it("un serveur MCP du registre garde son état réel", () => {
    useCockpitStore.setState({ activeViewParam: "mcp" });
    rendre();
    expect(screen.getAllByText("déconnecté").length).toBeGreaterThan(0);
  });

  it("un coût illisible le dit, sans jauge", () => {
    caps.erreur = true;
    useCockpitStore.setState({ activeViewParam: "outils" });
    rendre();
    expect(screen.getByText(/coût en contexte est illisible/)).toBeInTheDocument();
    expect(screen.queryByRole("meter")).toBeNull();
    caps.erreur = false;
  });
});
