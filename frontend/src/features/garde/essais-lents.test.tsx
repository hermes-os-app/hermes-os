import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EssaisLentsDTO } from "@/services/api/essais-lents";
import { EssaisLents, resumeEssais } from "./essais-lents";

const PASSAGE = { le: 1_798_000_000, duree_s: 600, reussis: 35, echecs: [], sautes: [], carte: "", interrompu: "" };
let etat: EssaisLentsDTO, installe: boolean;
const monter = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><EssaisLents /></QueryClientProvider>);

beforeEach(() => {
  etat = { resultat: null, programme: false }; installe = true;
  vi.stubGlobal("fetch", vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "PUT") etat = { ...etat, programme: installe && JSON.parse(String(init.body)).programme };
    return { ok: true, status: 200, statusText: "OK", json: async () => etat, text: async () => JSON.stringify(etat) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Essais de la semaine", () => {
  it("un échec passe avant le nombre de réussites", () => {
    expect(resumeEssais({ resultat: PASSAGE, programme: true })).toBe("35 réussis");
    expect(resumeEssais({ resultat: { ...PASSAGE, echecs: [{ nom: "a", raison: "b" }] }, programme: true })).toBe("1 en échec");
    expect(resumeEssais({ resultat: { ...PASSAGE, interrompu: "arrêté" }, programme: true })).toBe("passage interrompu");
  });

  it("dit pourquoi les essais avec un vrai modèle n'ont pas été joués", async () => {
    etat = { programme: true, resultat: { ...PASSAGE, sautes: [{ nom: "x", raison: "y" }], carte: "la carte sert à : Studio" } };
    monter();
    fireEvent.click(await screen.findByRole("button", { name: /Essais de la semaine.*35 réussis/ }));
    expect(await screen.findByText(/n’ont pas été joués : la carte sert à : Studio/)).toBeTruthy();
  });

  it("programmer un minuteur absent le dit, au lieu de laisser croire à un passage dimanche", async () => {
    installe = false;
    monter();
    fireEvent.click(await screen.findByRole("button", { name: /Essais de la semaine.*jamais joués/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Les jouer chaque dimanche" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/pas installé/);
  });
});
