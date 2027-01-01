import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TravailFactory } from "@/services/client";
import { MettreEnLigne, SitesEnLigne } from "./mise-en-ligne";

const SITE = { site: "vitrine", portee: "internet", adresse: "https://pc:10000/sites/vitrine/", servie: "2026-12-23_12h4530", versions: ["2026-12-23_12h4530", "2026-12-20_18h0212"], le: 1 };
let examen: Record<string, unknown>, statut: string, sites: unknown[];
let appels: { url: string; methode: string; corps: Record<string, unknown> | null }[] = [];
const monter = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => {
  appels = []; statut = "accord"; sites = [SITE]; examen = { possible: true, fichiers: 3, octets: 1_200_000, bloquants: [], alertes: [] };
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const methode = init?.method ?? "GET";
    appels.push({ url: String(url), methode, corps: init?.body ? JSON.parse(String(init.body)) : null });
    const d = String(url).includes("/examen/") ? examen : methode === "POST" && String(url).endsWith("/sites") ? { statut, adresse: SITE.adresse, sites } : { sites };
    return { ok: true, status: 200, statusText: "OK", json: async () => d, text: async () => JSON.stringify(d) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Mettre un site en ligne", () => {
  const travail = { id: "t1", titre: "Vitrine" } as TravailFactory;

  it("part pour mes appareils par défaut, et dit que rien n'est en ligne tant que l'accord manque", async () => {
    monter(<MettreEnLigne travail={travail} />);
    fireEvent.click(screen.getByRole("button", { name: /Mettre en ligne/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Demander la mise en ligne" }));
    expect(await screen.findByText(/Rien n'est en ligne/)).toBeInTheDocument();
    expect(appels.find((a) => a.methode === "POST")!.corps).toEqual({ travail: "t1", nom: "Vitrine", portee: "appareils" });
    // Changer de portée après coup est une autre demande : le bouton ne doit plus dire « j'ai accepté ».
    fireEvent.click(screen.getByRole("button", { name: "Tout Internet" }));
    expect(screen.getByRole("button", { name: "Demander la mise en ligne" })).toBeInTheDocument();
  });

  it("un site qui contient une clé ne peut pas partir", async () => {
    examen = { possible: false, fichiers: 3, octets: 1, bloquants: ["app.js contient une clé d'accès"], alertes: [] };
    monter(<MettreEnLigne travail={travail} />);
    fireEvent.click(screen.getByRole("button", { name: /Mettre en ligne/ }));
    expect(await screen.findByText(/app.js contient une clé d'accès/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Demander la mise en ligne" })).toBeDisabled();
  });

  it("revient à une version précédente, et ne retire qu'après confirmation", async () => {
    monter(<SitesEnLigne />);
    fireEvent.click(await screen.findByRole("button", { name: /Sites en ligne.*1 public/ }));
    fireEvent.change(screen.getByLabelText("Version servie de vitrine"), { target: { value: "2026-12-20_18h0212" } });
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "POST", corps: { version: "2026-12-20_18h0212" } }));
    fireEvent.click(screen.getByRole("button", { name: "Retirer" }));
    expect(appels.some((a) => a.methode === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Confirmer le retrait" }));
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "DELETE" }));
  });
});
