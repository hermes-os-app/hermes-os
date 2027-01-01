import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const appels: [string, string][] = [];
let refuser: string | null = null;
vi.mock("@/services/client", () => ({
  memoryClient: {
    etat: async (id: string, etat: string) => {
      if (id === refuser) throw new Error("coupure");
      appels.push([id, etat]);
    },
  },
}));
vi.mock("@/hooks/use-api", () => ({
  useMemoryCycle: () => ({
    isPending: false,
    mutate: (f: () => Promise<unknown>, o?: { onError?: (e: unknown) => void }) => { f().catch((e) => o?.onError?.(e)); },
  }),
}));

import { TriGroupes } from "./tri-groupes";

const s = (id: string) => ({ id, content: `souvenir ${id}`, created_at: null, project_id: null, double_de: null });
const passager = { groupe: "passager", titre: "Instants de conversation", raison: "r", ecarter: true, souvenirs: [s("a"), s("b"), s("c")] };
const durable = { groupe: "durable", titre: "À lire", raison: "r", ecarter: false, souvenirs: [s("d")] };

beforeEach(() => { appels.length = 0; refuser = null; });

describe("tri par groupe de la quarantaine", () => {
  it("n'offre aucun geste de lot sur les souvenirs à lire", () => {
    render(<TriGroupes groupes={[durable]} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("garde ce qui est décoché, écarte le reste, et l'annulation survit à la relecture de la liste", async () => {
    const { rerender } = render(<TriGroupes groupes={[passager, durable]} />);
    fireEvent.click(screen.getByLabelText("souvenir b"));
    fireEvent.click(screen.getByRole("button", { name: "Écarter 2" }));
    await screen.findByRole("button", { name: "Annuler (2 écartés)" });
    expect(appels).toEqual([["a", "obsolete"], ["c", "obsolete"]]);
    rerender(<TriGroupes groupes={[durable]} />);
    fireEvent.click(screen.getByRole("button", { name: "Annuler (2 écartés)" }));
    await waitFor(() => expect(appels.slice(2)).toEqual([["a", "actif"], ["c", "actif"]]));
  });

  it("une coupure au milieu n'annonce que ce qui est fait", async () => {
    refuser = "b";
    render(<TriGroupes groupes={[passager]} />);
    fireEvent.click(screen.getByRole("button", { name: "Écarter les 3" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("coupure");
    expect(screen.getByRole("button", { name: "Annuler (1 écarté)" })).toBeInTheDocument();
  });
});
