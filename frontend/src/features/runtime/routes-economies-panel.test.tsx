/**
 * §9.3 A-5/A-6 (2026-09-29) : routes (agent, modèle) et équivalent cloud.
 * Incidents empêchés : un « 100 % » affiché pour une route qui n'a rien
 * terminé (le cockpit a déjà rendu `success_rate ?? 100`), et un montant
 * inventé quand le catalogue de prix n'a pas répondu.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RoutesEconomiesPanel, libelleTaux, montant, type Route } from "./routes-economies-panel";

const ROUTE: Route = {
  source: "audit", agent: "hermes_prime", modele: "ornith-1.5-9b-mtp-192k",
  executions: 18, terminees: 18, reussies: 17, taux_reussite: 94.4,
  duree_p50_s: 0.22, duree_p95_s: 10.79, ttft_p50_s: 0.14, debit_moyen_tps: 58.6,
};

function rendre(routes: unknown, economies: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => ({
    ok: true, json: async () => (url.includes("economies") ? economies : routes),
  })));
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <RoutesEconomiesPanel />
    </QueryClientProvider>,
  );
}

describe("RoutesEconomiesPanel", () => {
  it("rend les routes et l'équivalent cloud mesurés", async () => {
    rendre(
      { missions: { disponible: true, donnees: [] },
        conversation: { disponible: true, donnees: [ROUTE] } },
      { disponible: true, donnees: {
        jetons_locaux: { entree: 0, sortie: 733, dont_conversation_sortie: 733 },
        runs: { local: 0, cloud: 0, non_attribue: 0 }, cout_cloud_reel_usd: 0,
        equivalent_cloud_usd: { "~anthropic/claude-sonnet-latest": 0.0073, "~anthropic/claude-haiku-latest": null },
        note: "plancher" } },
    );
    expect(await screen.findByText(/ornith-1.5-9b-mtp-192k/)).toBeInTheDocument();
    expect(screen.getByText("94.4 %")).toBeInTheDocument();
    expect(screen.getByText("Aucune exécution enregistrée.")).toBeInTheDocument();
    expect(await screen.findByText(/claude-sonnet-latest : 0.73 ¢/)).toBeInTheDocument();
    expect(screen.getByText(/claude-haiku-latest : —/)).toBeInTheDocument();
  });

  it("n'affiche jamais un taux sur rien", () => {
    expect(libelleTaux({ ...ROUTE, terminees: 0, reussies: 0, taux_reussite: null })).toBe("non mesuré");
    expect(montant(null)).toBe("—");
    expect(montant(4.5)).toBe("4.50 $");
  });
});
