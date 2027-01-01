import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SauvegardesDTO } from "@/services/api/sauvegardes";
import { Sauvegardes, resumeSauvegardes } from "./sauvegardes";

const COPIE = { le: 1_798_000_000, octets: 9 * 1024 ** 3, duree_s: 60, fichier: "/d/a.tar.zst", bases: 10, lignes: 5000, fichiers: 9, ratees: [] };
const ETAT: SauvegardesDTO = {
  reglages: { disque: "", disque_chiffre: "", dossiers: [] }, disques: [{ point: "/disque/a", libre: 1024 ** 4, total: 1024 ** 4 }],
  resultats: {}, estimation: { octets: 2 * 1024 ** 3, bases: 10, ecartes: [{ chemin: "voix/moteurs", octets: 9 * 1024 ** 3, raison: "moteurs de voix" }] }, cle: "", programmee: false,
};
let etat = ETAT;
let appels: { url: string; methode: string; corps: unknown }[] = [];
const monter = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Sauvegardes /></QueryClientProvider>);

beforeEach(() => {
  etat = ETAT; appels = [];
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    appels.push({ url: String(url), methode: init?.method ?? "GET", corps: init?.body ? JSON.parse(String(init.body)) : null });
    if (init?.method === "PUT") etat = { ...ETAT, reglages: JSON.parse(String(init.body)), cle: "/config/cle-sauvegardes.txt", programmee: true };
    return { ok: true, status: 200, statusText: "OK", json: async () => etat, text: async () => JSON.stringify(etat) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Sauvegardes", () => {
  it("une panne passe avant la date de la dernière réussite", () => {
    expect(resumeSauvegardes(ETAT)).toBe("aucun disque choisi");
    expect(resumeSauvegardes({ ...ETAT, resultats: { copie: COPIE, echec_copie: { le: 1, raison: "x" } } })).toBe("dernière copie en échec");
    expect(resumeSauvegardes({ ...ETAT, resultats: { copie: COPIE, essai: { le: 1, fait: false, detail: "" } } })).toBe("restauration en échec");
    expect(resumeSauvegardes({ ...ETAT, resultats: { copie: COPIE } })).toMatch(/^copie du/);
  });

  it("choisir un disque chiffré dit où est la clé et pourquoi la noter ailleurs", async () => {
    monter();
    fireEvent.click(await screen.findByRole("button", { name: /Sauvegardes.*aucun disque choisi/ }));
    fireEvent.change(await screen.findByLabelText("Copie chiffrée sur"), { target: { value: "/disque/a" } });
    fireEvent.change(screen.getByLabelText(/Autres dossiers/), { target: { value: "/notes\n\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(appels.find((a) => a.methode === "PUT")).toEqual({ url: expect.stringMatching(/\/sauvegardes\/reglages$/), methode: "PUT", corps: { disque: "", disque_chiffre: "/disque/a", dossiers: ["/notes"] } }));
    expect((await screen.findByText(/gestionnaire de mots de passe/)).textContent).toMatch(/cle-sauvegardes\.txt/);
  });

  it("une copie qui a sauté des fichiers le dit", async () => {
    etat = { ...ETAT, resultats: { copie: { ...COPIE, ratees: ["a", "b", "c", "d", "e", "f"] } } };
    monter();
    fireEvent.click(await screen.findByRole("button", { name: /Sauvegardes/ }));
    expect((await screen.findByRole("status")).textContent).toBe("6 fichiers mal lus pendant la dernière copie : a, b, c, d, e, et 1 de plus.");
  });

  it("un disque choisi sans minuteur installé n'est pas une sauvegarde", async () => {
    etat = { ...ETAT, reglages: { ...ETAT.reglages, disque: "/disque/a" } };
    monter();
    fireEvent.click(await screen.findByRole("button", { name: /Sauvegardes/ }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/aucune copie ne partira/);
  });
});
