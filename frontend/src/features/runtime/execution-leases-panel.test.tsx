/**
 * §9.1 (2026-09-28) : le panneau des baux d'exécution. Il doit dire qui
 * tient la carte, pourquoi une réservation est vide (résident, partagé…),
 * et nommer les chemins qui n'ont pas déclaré leur décision — jamais un
 * « aucun » rassurant quand la réponse est illisible.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ExecutionLeasesPanel } from "./execution-leases-panel";

function rendre(payload: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => payload }));
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ExecutionLeasesPanel />
    </QueryClientProvider>,
  );
}

const BAIL = {
  lease_id: "abc", source: "mission", model: "qwen3.8-27b-iq3s-64k", runtime_id: "llamacpp",
  task_type: "code_generation", decideur: "AdaptiveRouter + arbitrer (HOS-243)", raison: "",
  reservation: "résident", resource_bytes: null, served_context: 65536, implicite: false, attente_s: 0,
};

describe("ExecutionLeasesPanel", () => {
  it("montre le bail actif et pourquoi il ne réserve rien", async () => {
    rendre({ actifs: [BAIL], recents: [BAIL], refus: [], implicites: {}, evictions: 0, gestionnaire: true });
    expect(await screen.findByText("qwen3.8-27b-iq3s-64k")).toBeInTheDocument();
    expect(screen.getByText("RÉSIDENT")).toBeInTheDocument();
    expect(screen.getByText(/tous les chemins ont déclaré/)).toBeInTheDocument();
  });

  it("nomme les chemins sans décision déclarée et les refus", async () => {
    rendre({
      actifs: [], recents: [], evictions: 1, gestionnaire: true,
      implicites: { "implicite:reranker": 3 },
      refus: [{ source: "agent:hermes_prime", model: "x", raison: "llama-server tenu par mission", a: 0 }],
    });
    expect(await screen.findByText(/reranker \(3\)/)).toBeInTheDocument();
    expect(screen.getByText(/llama-server tenu par mission/)).toBeInTheDocument();
    expect(screen.getByText("Aucune exécution ne tient la carte.")).toBeInTheDocument();
  });

  it("dit l'erreur plutôt qu'un état vide sur une réponse illisible", async () => {
    rendre({ inattendu: true });
    expect(await screen.findByText(/Baux indisponibles/)).toBeInTheDocument();
  });
});
