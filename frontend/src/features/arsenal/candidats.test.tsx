import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GarderUnModele } from "./candidats";
import { CatalogueView } from "./catalogue-view";
import { nomsDeModeles } from "./candidats-logique";

const BRIEFING = "Côté famille, rien à fêter. Demain, Noël avec les beaux-parents.\n\nLe modèle Nemotron Labs Dory deux point zéro est disponible sur Hugging Face au format G G U F. Epic Games offre un jeu.";
const f = (nom: string, gio: number, tient: boolean) => ({ nom, morceaux: [nom], octets: gio * 1e9, gio, quant: nom.slice(2, -5), tient });
const CANDIDAT = {
  id: "c1", sujet: "Nemotron Labs Dory", extrait: "", le: 1, etat: "garde", depots: [{ depot: "nvidia/dory", telechargements: 3 }],
  fiche: { depot: "nvidia/dory", adresse: "", licence: { nom: "openmdw-1.1", libre: null }, ferme: false, architecture: "dory2", connue: true as boolean | null, fenetre: 262144, fichiers: [f("m-Q8_0.gguf", 20, false), f("m-Q4_K.gguf", 11.5, true)], conseille: "m-Q4_K.gguf" },
};
const m = (depot: string, place: string, plus = {}) => ({ depot, telechargements: 1200, aimes: 3, maj: null, ferme: false, architecture: "qwen3", parametres: 8e9, fenetre: 131072,
  licence: { nom: "mit", libre: true }, outils: true, reflexion: false, images: false, gio: 4.3, place, connue: true, adresse: "", garde: null, ...plus });
const CATALOGUE = { carte_gio: 16, modeles: [m("a/Petit-GGUF", "carte"), m("a/Moyen-GGUF", "partage"), m("a/Geant-GGUF", "trop"), m("a/Inconnu-GGUF", "carte", { connue: false })] };
let appels: { url: string; methode: string; corps: Record<string, unknown> | null }[] = [];
let etat: { candidats: unknown[] };
const monter = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const deplier = async (nom: RegExp) => fireEvent.click(await screen.findByRole("button", { name: nom }));

beforeEach(() => {
  appels = []; etat = { candidats: [CANDIDAT] };
  vi.stubGlobal("fetch", vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    appels.push({ url: String(url), methode: init?.method ?? "GET", corps: init?.body ? JSON.parse(String(init.body)) : null });
    const corps = String(url).includes("/catalogue?") ? CATALOGUE : String(url).endsWith("/disque") ? { fichiers: [{ chemin: "/lm/Phi.gguf", nom: "Phi.gguf", gio: 4 }] }
      : String(url).endsWith("/ouvrir") ? { ...etat, ouvert: "c1" } : etat;
    return { ok: true, status: 200, statusText: "OK", json: async () => corps, text: async () => JSON.stringify(corps) };
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Le catalogue de modèles", () => {
  it("le briefing propose ses modèles, et seule la phrase qui les nomme est gardée", async () => {
    expect(nomsDeModeles(BRIEFING).map((n) => n.nom)).toEqual(["Nemotron Labs Dory"]);
    monter(<GarderUnModele briefing={BRIEFING} />);
    await deplier(/Garder un modèle entendu/);
    fireEvent.click(screen.getByRole("button", { name: "Garder « Nemotron Labs Dory »" }));
    await screen.findByText(/Sa fiche t'attend/);
    const envoi = appels.find((a) => a.methode === "POST")!.corps!;
    expect(envoi.extrait).toMatch(/^Le modèle Nemotron/);
    expect(JSON.stringify(envoi)).not.toMatch(/famille|beaux-parents/);
  });

  it("propose le fichier conseillé et dit le poids avant de lancer", async () => {
    monter(<CatalogueView />);
    await screen.findByTestId("sujet");
    expect((screen.getByLabelText(/^Fichier/) as HTMLSelectElement).value).toBe("m-Q4_K.gguf");
    fireEvent.click(screen.getByRole("button", { name: /Essayer cette nuit \(11,5 Go à télécharger\)/ }));
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "POST", corps: { fichier: "m-Q4_K.gguf", quand: "nuit" } }));
  });

  it("ne laisse pas télécharger ce que le moteur ne sait pas ouvrir", async () => {
    etat = { candidats: [{ ...CANDIDAT, fiche: { ...CANDIDAT.fiche, connue: false } }] };
    monter(<CatalogueView />);
    await screen.findByTestId("sujet");
    expect(screen.getByText(/ne connaît pas encore cette architecture/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Essayer cette nuit/ })).toBeDisabled();
  });

  it("ne montre que ce que ce PC peut faire tourner, et dit ce qui est caché", async () => {
    monter(<CatalogueView />);
    expect(await screen.findByText("Petit")).toBeInTheDocument();
    expect(screen.getByText("Moyen")).toBeInTheDocument();
    expect(screen.getByText(/Partagé avec la mémoire du PC/)).toBeInTheDocument();
    expect(screen.queryByText("Geant")).toBeNull();
    fireEvent.click(screen.getByLabelText(/Seulement ce que ce PC peut faire tourner \(2 cachés\)/));
    expect(screen.getByText("Geant")).toBeInTheDocument();
    expect(screen.getByText(/Ton moteur ne le connaît pas encore/)).toBeInTheDocument();
  });

  it("ouvre un modèle du catalogue, un lien collé ou un fichier du disque", async () => {
    monter(<CatalogueView />);
    fireEvent.click(await screen.findByRole("button", { name: "Voir Petit-GGUF" }));
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "POST", corps: { adresse: "a/Petit-GGUF" } }));
    fireEvent.change(screen.getByLabelText(/Page Hugging Face, dépôt GitHub/), { target: { value: "https://github.com/o/r" } });
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir" }));
    await waitFor(() => expect(appels.filter((a) => a.corps?.adresse === "https://github.com/o/r")).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Voir Phi.gguf" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Voir Phi.gguf" }));
    await waitFor(() => expect(appels.some((a) => a.corps?.chemin === "/lm/Phi.gguf")).toBe(true));
  });

  it("un modèle essayé s'emploie, et un modèle employé ne se retire pas de la liste", async () => {
    const mesure = { charge_s: 3, ecriture_tok_s: 40, carte_gio: 6, fenetre: 65536, epreuves: [] };
    etat = { candidats: [{ ...CANDIDAT, etat: "fini", mesure, verdict: "Moyen" }] };
    monter(<CatalogueView />);
    fireEvent.click(await screen.findByRole("button", { name: "Employer ce modèle" }));
    await waitFor(() => expect(appels.at(-1)).toMatchObject({ methode: "POST", url: expect.stringContaining("/candidats/c1/emploi") }));
    cleanup();
    etat = { candidats: [{ ...CANDIDAT, etat: "fini", mesure, employe: "dory-perso" }] };
    monter(<CatalogueView />);
    expect(await screen.findByRole("button", { name: "Cesser de l'employer" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retirer de la liste" })).toBeNull();
  });
});
