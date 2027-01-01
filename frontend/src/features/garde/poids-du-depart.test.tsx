import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PoidsDuDepart, jamaisOuvertes } from "./poids-du-depart";
import type { Depart } from "@/services/outils-agent-client";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const competence = (nom: string, ouvertures: number | null) => ({ nom, jetons: 40, ouvertures });
const depart = (competences: ReturnType<typeof competence>[], rangees: string[] = []): Depart => ({
  jours: 60, rangees, pesee: { total: 22000, a: 1766800000, modele: "qwen4", outils: [{ nom: "terminal", jetons: 900 }], jetons_outils: 900, consigne_agent: [], jetons_consigne_agent: 0,
    consigne_hermes_os: [], jetons_consigne_hermes_os: 0, competences, jetons_competences: 120 },
});

describe("Ce que pèse le départ", () => {
  it("un usage inconnu n'est jamais proposé au rangement", () => {
    expect(jamaisOuvertes(depart([competence("tdd", 3), competence("cuisine", 0), competence("jeux", null), competence("vieux", 0)], ["vieux"]))).toEqual(["cuisine"]);
  });

  it("une consigne retenue s'oublie en deux gestes, elle ne se retrouve pas", async () => {
    const effaces: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL, i?: RequestInit) => {
      if (i?.method === "DELETE") effaces.push(String(u));
      const d = String(u).includes("corrections") ? { corrections: [{ id: "k1", texte: "Réponds court", projet_id: "", cree: 1 }] } : depart([]);
      return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d), headers: new Headers() };
    }));
    render(<QueryClientProvider client={new QueryClient()}><PoidsDuDepart /></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Ce que pèse le départ.*22/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Oublier Réponds court" }));
    expect(effaces).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /Confirmer/ }));
    await waitFor(() => expect(effaces[0]).toMatch(/corrections\/k1$/));
  });

  it("range d'un coup celles qui ne servent pas, à une adresse écrite une seule fois", async () => {
    const envois: [string, string][] = [];
    const d = depart([competence("tdd", 3), competence("cuisine", 0)]);
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL, i?: RequestInit) => { envois.push([String(u), String(i?.body ?? "")]); return { ok: true, status: 200, json: async () => d, text: async () => "" }; }));
    render(<QueryClientProvider client={new QueryClient()}><PoidsDuDepart /></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Ce que pèse le départ.*22/ }));
    fireEvent.click(screen.getByRole("button", { name: /Ranger les 1 jamais/ }));
    await waitFor(() => expect(envois.some(([, corps]) => corps === '{"noms":["cuisine"],"rangee":true}')).toBe(true));
    for (const [u] of envois.filter(([x]) => x.includes("/system/"))) expect(u.split("/system/").length).toBe(2), expect(u.match(/api\/v1/g)?.length ?? 1).toBe(1);
  });
});
