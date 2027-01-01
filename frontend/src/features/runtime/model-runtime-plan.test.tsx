/**
 * Le panneau « Planification actuelle » lit le contrat réel (2026-09-30).
 * Incident empêché : il attendait un objet `decision` imbriqué que
 * `ModelLease.to_dict()` n'a jamais envoyé, et affichait en permanence
 * « Planification indisponible : Invalid runtime plan payload » — puis,
 * une fois lisible, « REFUSÉ » pour un plan qui ne réserve jamais rien.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ModelRuntimePlan } from "./model-runtime-plan";

// Relevé tel quel sur GET /system/model-runtime/plan, 2026-09-30.
const PLAN_REEL = {
  task_type: "conversation", role: "swift", model: "lfm2.5-8b-a1b-128k", tier: "turbo",
  reason: "model already loaded in VRAM, reused without quality downgrade", thinking: false,
  num_ctx: 131072, switch_cost_s: 0.0, context_profile: "interactive", reasoning_effort: null,
  reasoning_budget_tokens: null, request_source: "runtime-center", requested_context: null,
  runtime_id: "llamacpp", allocation_id: null, resource_bytes: null, admitted: false,
  ctk: "f16", ctv: "f16", device: "ROCm0", flash_attn: "on", gpu_layers: 999, slots: 1,
  served_context: 131072,
};

describe("ModelRuntimePlan", () => {
  it("rend le plan à plat que sert le backend", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => PLAN_REEL }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ModelRuntimePlan />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("lfm2.5-8b-a1b-128k")).toBeInTheDocument();
    expect(screen.getByText(/131\s072 · KV f16\/f16/)).toBeInTheDocument();
    expect(screen.getByText("aucune (plan seul)")).toBeInTheDocument();
    expect(screen.queryByText(/Invalid runtime plan payload/)).not.toBeInTheDocument();
    expect(screen.queryByText("REFUSÉ")).not.toBeInTheDocument();
  });
});
