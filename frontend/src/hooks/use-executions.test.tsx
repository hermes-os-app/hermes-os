import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const clients = vi.hoisted(() => ({
  ancien: { list: vi.fn(async () => []) },
  vue: {
    list: vi.fn(async () => [
      { id: "m1", mode: "mission", titre: "Une", statut: "completed", phase: "terminee", vivant: false,
        cree_le: null, progression: 100, taches: 1, projet: "" },
      { id: "m2", mode: "mission", titre: "Deux", statut: "running", phase: "interrompue", vivant: false,
        cree_le: null, progression: 50, taches: 2, projet: "" },
    ]),
  },
}));

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  executionClient: clients.ancien,
  executionsClient: clients.vue,
}));

import { useExecutions } from "@/hooks/use-api";
import { useListeExecutions } from "@/hooks/use-executions";

function Ancien() {
  const { data } = useExecutions();
  return <p>ancien:{data ? data.length : "…"}</p>;
}

function Vue() {
  const { data } = useListeExecutions();
  return <p>vue:{data ? data.length : "…"}</p>;
}

describe("clés de cache de la vue d'exécution", () => {
  /** Smoke test navigateur du 2026-10-07 : l'historique affichait « Aucune
   *  exécution » au-dessus de six missions. `useExecutions` (ancienne route
   *  `/execution`, monté en même temps) et `useListeExecutions` partageaient
   *  la clé `["executions"]` : la vue lisait le `[]` de l'autre route. */
  it("l'ancienne route /execution ne masque pas la liste des exécutions", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <Ancien />
        <Vue />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText("vue:2")).toBeTruthy());
    expect(screen.getByText("ancien:0")).toBeTruthy();
    expect(clients.vue.list).toHaveBeenCalled();
  });
});
