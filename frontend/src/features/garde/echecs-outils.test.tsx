import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { EchecsOutils } from "./echecs-outils";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Outils en échec", () => {
  it("un appel mal écrit, une erreur et un refus restent distincts, et la période se choisit", async () => {
    const urls: string[] = [];
    const d = { jours: 7, appels: 20, rates: 3, lignes: [{ outil: "agenda.lire", modele: "qwen4", appels: 9, mal_ecrit: 2, erreur: 1, refuse: 4, dernier: 1766800000, raison: "il manque du" }] };
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => { urls.push(String(u)); return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d) }; }));
    render(<QueryClientProvider client={new QueryClient()}><EchecsOutils /></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Outils en échec.*3 sur 20/ }));
    expect(screen.getByText("3 / 9")).toBeTruthy();
    expect(screen.getByText(/2 mal écrits, 1 en erreur, 4 refusés/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "30 jours" }));
    expect(await screen.findByText("agenda.lire")).toBeTruthy();
    expect(urls.some((u) => u.endsWith("jours=30"))).toBe(true);
    // Le préfixe de l'API posé deux fois : le panneau n'aurait jamais rien affiché en service.
    for (const u of urls) expect(u.split("/api/").length).toBeLessThanOrEqual(2);
  });
});
