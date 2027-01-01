/** Évolution : les gestes qui engagent exigent un nom d'opérateur, et le
 *  geste envoyé porte ce nom ; une décision sans issue n'est pas « en cours ». */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const action = vi.hoisted(() => vi.fn());

vi.mock("./progres", () => ({ Progres: () => null }));
vi.mock("@/hooks/use-api", () => {
  const q = (data: unknown) => ({ data, isLoading: false, isError: false, isSuccess: true, error: null });
  const m = () => ({ mutate: vi.fn(), isPending: false, isError: false });
  return {
    useIntelligenceEvolution: () => q({ proposals: [{
      proposal_id: "p1", created_at: 0, kind: "system_detection", applicable: false, status: "detected",
      title: "Agent success rate low", description: "", target: "agent", provenance: "e",
      risk: { level: "medium" }, expected: { basis: "heuristic_estimate", gain_percent: 25, confidence: 0.75 },
    }] }),
    useIntelligenceEvolutionAction: () => ({ mutate: action, isPending: false, isError: false }),
    useDetectFromRegret: m, useDriftScan: m, useDriftAck: m, useShadowConfig: m, useEvolutionAction: m,
    useEvolutionProposals: () => q([]), useEvolutionReports: () => q([]),
    useModelIntelligence: () => q({ data: { total_runs: 423 } }),
    useIntelligenceDecisions: () => q({ total: 1, decisions: [{
      decision_id: "d1", created_at: 0, kind: "primary", task: { title: "[UX_REVIEW] Site" }, model: "qwen",
      runtime: null, num_ctx: null, policy_version: 0, confidence: 0.8, calibrated_confidence: null, estimates_source: null, outcome: null,
    }] }),
    useIntelligenceDecision: () => q({ decision: { decision_id: "d1" }, trace: [], children: [], shadows: [] }),
    useIntelligenceOverview: () => q({
      calibration: { verdict: "insufficient_data", decisions: 0, min_decisions: 20, ece: null },
      routing_health: { regret_rate: null, success_rate: null }, drift_alerts: [], learning_trend: [],
      counts: { decisions: 1, relations: 0 }, policy: { version: 0, provenance: "builtin", weights: {} },
    }),
    useModelEvolution: () => q({ underperforming: [] }),
    useIntelligencePolicy: () => q(undefined),
    useIntelligenceShadow: () => q(undefined),
    useIntelligenceMeasures: () => q({ measures: [] }),
  };
});
vi.mock("@tanstack/react-query", async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  useQuery: () => ({ data: { reglages: {}, livres: {}, propositions: [] }, isLoading: false, isError: false }),
  useMutation: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

import { EvolutionView } from "./evolution-view";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

describe("EvolutionView", () => {
  it("approuver exige un nom, puis envoie le geste signé", () => {
    render(<EvolutionView />);
    fireEvent.click(screen.getByRole("button", { name: "Les agents ratent trop de tâches" }));
    const approuver = screen.getByRole("button", { name: "Approuver" });
    expect(approuver).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Ton nom, pour signer"), { target: { value: "Camille" } });
    fireEvent.click(screen.getByRole("button", { name: "Approuver" }));
    expect(action).toHaveBeenCalledWith({ id: "p1", action: "approve", body: { by: "Camille", reason: "approve" } });
  });

  it("le gain est dit annoncé, la décision sans issue « non jugée »", () => {
    render(<EvolutionView />);
    expect(screen.getByText("1 signal détecté, aucun encore appliqué")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Les agents ratent trop de tâches" }));
    expect(screen.getByRole("columnheader", { name: "Gain annoncé" })).toBeInTheDocument();
    expect(screen.getByText("+25 %")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pourquoi Hermes a choisi tel modèle" }));
    expect(screen.getByRole("button", { name: "Revue du parcours · Site" })).toBeInTheDocument();
    expect(screen.getByText("non jugée")).toBeInTheDocument();
    expect(screen.queryByText("en cours")).toBeNull();
  });
});
