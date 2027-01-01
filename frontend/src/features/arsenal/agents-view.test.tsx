import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Agent } from "@/types/hermes";

const etat = vi.hoisted(() => ({ agents: [] as unknown[], erreur: null as Error | null, appels: [] as string[] }));

vi.mock("@/hooks/use-api", () => ({
  useAgents: () => ({ data: etat.erreur ? undefined : etat.agents, isLoading: false, isError: !!etat.erreur, error: etat.erreur }),
  useExecutionStatistics: () => ({ data: undefined }),
  useCollaborationMessages: () => ({ data: [
    { id: "1", from_agent: "atlas", to_agent: "aegis", type: "DIRECT", content: "", timestamp: "" },
    { id: "2", from_agent: "atlas", to_agent: "aegis", type: "DIRECT", content: "", timestamp: "" },
  ] }),
}));
vi.mock("@/services/client", () => ({
  agentsClient: {
    pause: (id: string) => { etat.appels.push(`pause:${id}`); return Promise.resolve({}); },
    start: (id: string) => { etat.appels.push(`start:${id}`); return Promise.resolve({}); },
    stop: (id: string) => { etat.appels.push(`stop:${id}`); return Promise.resolve({}); },
  },
}));

import { AgentsView } from "./agents-view";
import { demandesRecues, tauxMesure } from "./agents-logique";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

function agent(p: Partial<Agent>): Agent {
  return { id: "id-aegis", name: "aegis", type: "", status: "READY", capabilities: ["security_audit"],
    success_rate: 100, total_tasks: 0, successful_tasks: 0, failed_tasks: 0, trust_score: 50, trust_level: "unknown", ...p };
}

function rendre() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><AgentsView /></QueryClientProvider>);
}

describe("registre des agents", () => {
  it("HOS-236 : zéro tâche se lit « non mesuré », pas 100 %", () => {
    expect(tauxMesure(agent({}))).toBeNull();
    etat.erreur = null;
    etat.agents = [agent({})];
    rendre();
    expect(screen.getAllByText("non mesuré").length).toBeGreaterThan(0);
    expect(screen.queryByText("100 %")).toBeNull();
  });

  it("compte les demandes reçues par expéditeur, sur les messages réels", () => {
    expect(demandesRecues([
      { id: "1", from_agent: "atlas", to_agent: "aegis", type: "DIRECT", content: "", timestamp: "" },
      { id: "2", from_agent: "kronos", to_agent: "echo", type: "DIRECT", content: "", timestamp: "" },
    ], "aegis")).toEqual([{ de: "atlas", n: 1 }]);
  });

  it("un registre illisible le dit, sans agent supposé", () => {
    etat.erreur = new Error("503 : indisponible");
    rendre();
    expect(screen.getByText(/Registre illisible : 503/)).toBeInTheDocument();
    etat.erreur = null;
  });

  it("l'arrêt demande une confirmation, puis appelle la vraie route", async () => {
    etat.appels = [];
    etat.agents = [agent({})];
    rendre();
    fireEvent.click(screen.getByText("Arrêter"));
    expect(etat.appels).toEqual([]);
    fireEvent.click(screen.getByText("Confirmer l'arrêt de Aegis"));
    await waitFor(() => expect(etat.appels).toEqual(["stop:id-aegis"]));
    fireEvent.click(screen.getByText("Mettre en pause"));
    await waitFor(() => expect(etat.appels).toContain("pause:id-aegis"));
  });
});
