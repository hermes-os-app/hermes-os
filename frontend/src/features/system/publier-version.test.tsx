/** Le bouton « Publier » : absent chez les autres, jamais d'envoi sans confirmation, et les canaux cachés aux copies signées. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { majClient, type VueMaj, type VuePublication } from "@/services/client";
import { MisesAJour } from "./mises-a-jour";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  majClient: { etat: vi.fn(), publication: vi.fn(), publier: vi.fn() },
}));

const maj = (p: Partial<VueMaj>): VueMaj => ({ verification: { composants: {} }, operation: null, historique: [], bloquants: [], llamacpp_precedent: false, intervalle_s: 86400, ...p });
const pub = (p: Partial<VuePublication> = {}): VuePublication => ({ derniere: null, prochaine: "2026.12.28.10", nouveautes: ["Un titre"], refus: "", suivi: null, ...p });

function poser(vue: Partial<VueMaj>) {
  vi.mocked(majClient.etat).mockResolvedValue(maj(vue));
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MisesAJour /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("publier une version", () => {
  it("n'existe pas chez les autres, et ne demande rien au backend", async () => {
    poser({ canal: "stable", source_signee: true, peut_publier: false });
    await screen.findByText(/Rien à installer/);
    await waitFor(() => expect(screen.getByTestId("maj-hermes_os")).toBeTruthy());
    expect(screen.queryByTestId("publier-version")).toBeNull();
    expect(majClient.publication).not.toHaveBeenCalled();
    expect(screen.queryByText("Versions proposées")).toBeNull();
  });

  it("montre ce qui part, et n'envoie qu'après confirmation", async () => {
    vi.mocked(majClient.publication).mockResolvedValue(pub());
    vi.mocked(majClient.publier).mockResolvedValue(pub({ suivi: { statut: "en_cours", message: "", journal: [{ t: 1, message: "Copie du code" }] } }));
    poser({ peut_publier: true });
    fireEvent.click(await screen.findByRole("button", { name: "Publier la version 2026.12.28.10" }));
    expect(screen.getByText("Un titre")).toBeTruthy();
    expect(majClient.publier).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Publier" }));
    expect(await screen.findByText("Copie du code…")).toBeTruthy();
  });

  it("dit pourquoi rien ne peut partir, sans bouton", async () => {
    vi.mocked(majClient.publication).mockResolvedValue(pub({ refus: "rien de nouveau depuis la dernière version publiée" }));
    poser({ peut_publier: true });
    expect(await screen.findByText(/rien de nouveau/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Publier/ })).toBeNull();
  });
});
