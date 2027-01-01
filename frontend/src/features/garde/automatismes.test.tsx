import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AutomatismesTiroir, CarteAutomatismes } from "./automatismes";
import { ReglesAvant } from "./regles-avant";

const ETAT = {
  regles: [{ id: "a1", quand: "file_terminee", alors: "planche", texte: "", contient: "", active: true, phrase: "Quand la file du Studio est terminée, envoyer la planche des rendus sur Telegram.", dernier: { le: 1_798_000_000, sujet: "h3", fait: false, detail: "aucun rendu à montrer" } }],
  passages: [], routines: [{ id: "r1", nom: "Veille" }],
  quand: [{ id: "file_terminee", phrase: "la file du Studio est terminée" }, { id: "horaire", phrase: "il est une heure donnée" }],
  alors: [{ id: "planche", phrase: "envoyer la planche", reglage: "" }, { id: "telephone", phrase: "prévenir le téléphone", reglage: "texte" }, { id: "routine", phrase: "lancer une routine", reglage: "routine" }],
};
const AVANT = {
  regles: [{ id: "r1", avant: "commande", alors: "demander", contient: "docker", texte: "", active: true, phrase: "Avant de lancer une commande (contenant « docker »), demander mon accord.", passages: 0, dernier: null }],
  avant: [{ id: "commande", phrase: "lancer une commande" }, { id: "tout", phrase: "n'importe quelle action" }],
  alors: [{ id: "demander", phrase: "demander mon accord" }, { id: "rappeler", phrase: "se rappeler une consigne" }],
};
let appels: { url: string; methode: string; corps: Record<string, unknown> | null }[] = [];
const monter = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => {
  appels = [];
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    appels.push({ url: String(url), methode: init?.method ?? "GET", corps: init?.body ? JSON.parse(String(init.body)) : null });
    const v = String(url).endsWith("/essai") ? { fait: false, detail: "Le téléphone recevrait : « Pause »." } : String(url).includes("/security/avant") ? AVANT : ETAT;
    return { ok: true, status: 200, statusText: "OK", json: async () => v, text: async () => JSON.stringify(v) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Automatismes", () => {
  it("la carte dit la règle en une phrase et signale son échec sans ouvrir le tiroir", async () => {
    monter(<CarteAutomatismes ouvrir={() => {}} />);
    expect((await screen.findByTestId("automatismes")).textContent).toMatch(/1 en échec|Lecture/);
    await screen.findByRole("switch", { name: /Quand la file du Studio est terminée/ });
    expect(screen.getByTestId("automatismes").textContent).toMatch(/aucun rendu à montrer/);
  });

  it("sans aucune règle, une est prête : rien n'est actif avant le geste", async () => {
    const regles = ETAT.regles;
    ETAT.regles = [];
    try {
      monter(<CarteAutomatismes ouvrir={() => {}} />);
      const bouton = await screen.findByRole("button", { name: /^Activer/ });
      expect(appels.every((x) => x.methode === "GET")).toBe(true);
      fireEvent.click(bouton);
      await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "POST", corps: { quand: "file_terminee", alors: "planche" } }));
    } finally { ETAT.regles = regles; }
  });

  it("couper une règle ne la réécrit pas : seul son interrupteur part", async () => {
    monter(<CarteAutomatismes ouvrir={() => {}} />);
    fireEvent.click(await screen.findByRole("switch"));
    await waitFor(() => expect(appels.at(-1)).toEqual({ url: expect.stringMatching(/automatismes\/a1$/), methode: "PATCH", corps: { active: false } }));
  });

  it("le formulaire ne demande que ce que la règle utilise, et l'essai n'envoie rien", async () => {
    monter(<AutomatismesTiroir />);
    await screen.findByLabelText("Quand");
    expect(screen.queryByLabelText("Heure")).toBeNull();
    fireEvent.change(screen.getByLabelText("Quand"), { target: { value: "horaire" } });
    fireEvent.change(screen.getByLabelText("Alors"), { target: { value: "telephone" } });
    fireEvent.change(screen.getByLabelText(/^Message/), { target: { value: "Pause" } });
    fireEvent.click(screen.getByRole("button", { name: "mardi" }));
    fireEvent.click(screen.getByRole("button", { name: "Essayer à blanc" }));
    await screen.findByText(/Rien n'est parti/);
    expect(appels.at(-1)?.url).toMatch(/\/essai$/);
    expect(appels.at(-1)?.corps).toMatchObject({ quand: "horaire", heure: "18:30", jours: [1], alors: "telephone", texte: "Pause" });
  });

  it("une règle « avant une action » qui rappelle exige sa consigne, et part à la porte de sécurité", async () => {
    monter(<ReglesAvant />);
    await screen.findByRole("switch", { name: /contenant « docker »/ });
    fireEvent.change(screen.getByLabelText("Hermes doit"), { target: { value: "rappeler" } });
    const consigne = screen.getByLabelText("Consigne à se rappeler") as HTMLInputElement;
    expect(consigne.required).toBe(true);
    fireEvent.change(consigne, { target: { value: "signe Cordialement" } });
    fireEvent.submit(consigne.closest("form")!);
    await waitFor(() => expect(appels.some((x) => x.methode === "POST" && x.url.endsWith("/security/avant/regles") && x.corps?.texte === "signe Cordialement")).toBe(true));
  });
});
