import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PlanningCarteDTO } from "@/services/api/carte";
import { LigneCarte, PlanningCarteTiroir, place } from "./planning-carte";

const T = 1_798_000_000;
const PLANNING: PlanningCarteDTO = {
  maintenant: T, debut: T - 7200, fin: T - 7200 + 86400, phrase: "La carte sert à : Sessions Claude.",
  attente: ["Chat attend depuis 15 h 05 que « Sessions Claude » ait fini."], reservation: null,
  lignes: [
    { usage: "studio", nom: "Studio", phrase: "Rien en cours, rien de prévu.", segments: [] },
    { usage: "claude", nom: "Sessions Claude", phrase: "« banc » depuis 14 h 40, heure de fin inconnue.", segments: [{ genre: "en_cours", debut: T - 3600, fin: null, texte: "", modele: "" }] },
  ],
};
let appels: { url: string; methode: string; corps: unknown }[] = [];
let refus = false;
const monter = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => {
  appels = []; refus = false;
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const methode = init?.method ?? "GET";
    appels.push({ url: String(url), methode, corps: init?.body ? JSON.parse(String(init.body)) : null });
    const v = methode === "GET" ? PLANNING : refus ? { detail: "Une réservation dure 12 h au plus." } : { ...PLANNING, reservation: { debut: T, fin: T + 3600, active: true } };
    return { ok: !(refus && methode !== "GET"), status: refus && methode !== "GET" ? 422 : 200, statusText: "x", json: async () => v, text: async () => JSON.stringify(v) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Planning de la carte graphique", () => {
  it("la carte Services dit qui tient la carte sans ouvrir le tiroir", async () => {
    const ouvrir = vi.fn();
    monter(<LigneCarte ouvrir={ouvrir} />);
    fireEvent.click(await screen.findByRole("button", { name: /Sessions Claude\. Quelqu'un attend/ }));
    expect(ouvrir).toHaveBeenCalled();
  });

  it("la frise dit en toutes lettres qui l'utilise et qui attend", async () => {
    monter(<PlanningCarteTiroir />);
    expect(await screen.findByText(/Chat attend depuis 15 h 05/)).toBeTruthy();
    expect(screen.getByTestId("frise-carte").textContent).toMatch(/heure de fin inconnue/);
  });

  it("une fin inconnue s'arrête à maintenant : la barre ne promet pas une heure", () => {
    expect(place(PLANNING.lignes[1].segments[0], PLANNING)).toEqual({ left: `${(3600 / 86400) * 100}%`, width: `${(3600 / 86400) * 100}%` });
  });

  it("réserver envoie la plage, et un refus se lit", async () => {
    monter(<PlanningCarteTiroir />);
    fireEvent.change(await screen.findByLabelText("De"), { target: { value: "21:00" } });
    refus = true;
    fireEvent.click(screen.getByRole("button", { name: "Réserver la carte" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/12 h au plus/);
    refus = false;
    fireEvent.click(screen.getByRole("button", { name: "Réserver la carte" }));
    await screen.findByText(/Réservation en cours/);
    expect(appels.at(-1)).toMatchObject({ url: expect.stringMatching(/resources\/carte\/reservation$/), methode: "POST", corps: { debut: "21:00", fin: "23:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Annuler la réservation" }));
    await waitFor(() => expect(appels.at(-1)?.methode).toBe("DELETE"));
  });
});
