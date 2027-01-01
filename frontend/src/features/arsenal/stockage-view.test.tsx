import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ElementStockage, StockageDTO } from "@/services/api/stockage";
import { StockageView, usage } from "./stockage-view";

const element = (x: Partial<ElementStockage>): ElementStockage => ({ chemin: "/ia/a.gguf", nom: "a.gguf", genre: "modele", octets: 20 * 1024 ** 3, ailleurs: "", roles: [], traitements: [], cite_par: [], etiquettes: [], utilise_le: null, utilise_source: "", refus: { deplacer: "", jeter: "" }, ...x });
const VUE: StockageDTO = {
  releve_le: 1_798_000_000, releve_en_cours: false, disque: { libre: 92 * 1024 ** 3, total: 643 * 1024 ** 3 },
  destinations: [{ point: "/disque/lent", libre: 300 * 1024 ** 3, total: 900 * 1024 ** 3 }], travail: null, derniers: [],
  elements: [element({}), element({ chemin: "/ia/b.gguf", nom: "b.gguf", roles: ["code"], utilise_le: 1_797_000_000, utilise_source: "chat", refus: { deplacer: "Ce modèle a un rôle.", jeter: "Ce modèle a un rôle." } })],
};
let appels: { url: string; methode: string; corps: unknown }[] = [];
const monter = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><StockageView /></QueryClientProvider>);

beforeEach(() => {
  appels = [];
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    appels.push({ url: String(url), methode: init?.method ?? "GET", corps: init?.body ? JSON.parse(String(init.body)) : null });
    const v = String(url).endsWith("/gestes") ? { statut: "approbation_requise", detail: "La demande est dans la Garde.", vue: VUE } : VUE;
    return { ok: true, status: 200, statusText: "OK", json: async () => v, text: async () => JSON.stringify(v) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Stockage", () => {
  it("une utilisation inconnue se dit inconnue, jamais « inutilisé »", async () => {
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "a.gguf" }));
    expect(screen.getByTestId("fiche-stockage").textContent).toMatch(/Dernière utilisation inconnue/);
  });

  it("un modèle qui a un rôle dit pourquoi on ne peut pas y toucher", async () => {
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "b.gguf" }));
    expect(screen.getByTestId("fiche-stockage").textContent).toMatch(/impossible\. Ce modèle a un rôle/);
    expect(screen.queryByRole("button", { name: "Mettre à la corbeille" })).toBeNull();
  });

  it("rien ne part sans le nom recopié en entier, et la suite se passe dans la Garde", async () => {
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "a.gguf" }));
    fireEvent.click(screen.getByRole("button", { name: "Déplacer sur un autre disque" }));
    const partir = screen.getByRole("button", { name: "Déplacer sur un autre disque" }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText(/recopie/), { target: { value: "a.ggu" } });
    expect(partir.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/recopie/), { target: { value: "a.gguf" } });
    fireEvent.click(partir);
    await screen.findByText("La demande est dans la Garde.");
    await waitFor(() => expect(appels.find((a) => a.url.endsWith("/stockage/gestes"))?.corps).toEqual({ chemin: "/ia/a.gguf", geste: "deplacer", confirmation: "a.gguf", point: "/disque/lent" }));
  });

  it("l'usage se lit en clair", () => {
    expect(usage(element({ roles: ["studio_reecriture"] }))).toBe("Réécriture du Studio");
    expect(usage(element({ traitements: ["Brouillon"] }))).toBe("Studio, 1 traitement");
    expect(usage(element({ etiquettes: ["x"] }))).toBe("Au catalogue, sans rôle");
  });
});
