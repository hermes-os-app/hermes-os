import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const f = vi.hoisted(() => ({ minis: vi.fn(), retirerMini: vi.fn() }));
vi.mock("@/services/api/applications", () => ({ applicationsClient: { minis: f.minis, retirerMini: f.retirerMini } }));
vi.mock("./mini-application", () => ({ MiniApplication: ({ id, onTexte }: { id: string; onTexte: (t: string) => void }) => <button onClick={() => onTexte("12 min")}>page {id}</button> }));

import { GaleriePages } from "./galerie-pages";

const page = { id: "m1", titre: "Minuteur de cuisson", quand: 1798400000 };
beforeEach(() => { f.minis.mockReset().mockResolvedValue({ pages: [page] }); f.retirerMini.mockReset().mockResolvedValue({}); });
afterEach(cleanup);
const ouvrir = () => { const g = { onFermer: vi.fn(), onTexte: vi.fn() }; render(<QueryClientProvider client={new QueryClient()}><GaleriePages {...g} /></QueryClientProvider>); return g; };

describe("La galerie des mini-pages", () => {
  it("rouvre une page, et ce qu'elle rend va dans le chat", async () => {
    const g = ouvrir();
    fireEvent.click(await screen.findByRole("button", { name: /^Minuteur de cuisson/ }));
    fireEvent.click(screen.getByRole("button", { name: "page m1" }));
    expect(g.onTexte).toHaveBeenCalledWith("12 min");
    expect(g.onFermer).toHaveBeenCalled();
  });

  it("retirer une page relit la liste", async () => {
    ouvrir();
    const bouton = await screen.findByRole("button", { name: "Retirer Minuteur de cuisson de la galerie" });
    f.minis.mockResolvedValue({ pages: [] });
    fireEvent.click(bouton);
    await waitFor(() => expect(f.retirerMini.mock.calls[0][0]).toBe("m1"));
    expect(await screen.findByText(/Aucune page encore/)).toBeTruthy();
  });

  it("une panne se dit au lieu de passer pour une galerie vide", async () => {
    f.minis.mockRejectedValue(new Error("503"));
    ouvrir();
    expect((await screen.findByRole("alert")).textContent).toContain("n'a pas répondu");
    expect(screen.queryByText(/Aucune page encore/)).toBeNull();
  });
});
