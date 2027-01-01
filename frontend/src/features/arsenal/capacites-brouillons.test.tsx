import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Brouillons } from "./capacites-brouillons";

const B = { id: "aaaaaaaaaaaa", le: Date.now() / 1000, genre: "conversation", source: "s", titre: "Publier un site", modele: "tiel", texte: "---\nname: x\n---", defauts: [] as string[], installe: null };
let etat: { brouillons: unknown[]; resultat: unknown };
const appels: { url: string; methode: string }[] = [];

beforeEach(() => {
  appels.length = 0; etat = { brouillons: [B], resultat: null };
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    appels.push({ url: String(url), methode: init?.method ?? "GET" });
    if (String(url).endsWith("/installer")) etat = { ...etat, resultat: { statut: "approbation_requise" } };
    return { ok: true, status: 200, statusText: "OK", json: async () => etat, text: async () => JSON.stringify(etat) };
  }));
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Brouillons /></QueryClientProvider>);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Une réussite devient une compétence", () => {
  it("des corrections non enregistrées ne partent jamais chez l'agent : le bouton change", async () => {
    fireEvent.click(await screen.findByRole("button", { name: /Publier un site/ }));
    expect(screen.getByRole("button", { name: "Donner à l'agent" })).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Mode d'emploi"), { target: { value: "autre texte" } });
    expect(screen.queryByRole("button", { name: "Donner à l'agent" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer mes corrections" }));
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "PUT" }));
  });

  it("dit que rien n'est écrit tant que l'accord manque", async () => {
    fireEvent.click(await screen.findByRole("button", { name: /Publier un site/ }));
    fireEvent.click(screen.getByRole("button", { name: "Donner à l'agent" }));
    expect(await screen.findByText(/rien n'a été écrit/)).toBeInTheDocument();
  });
});
