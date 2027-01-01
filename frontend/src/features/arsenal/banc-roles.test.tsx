import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";
import type { BancFicheDTO, BancPasseDTO, BancVueDTO } from "@/services/client";
import { aAppliquer, avisVersion, etatDeFiche, qualites, verdict } from "./banc-logique";
import { BancRoles } from "./banc-roles";

surveillerLesNoms();

const comp = (note: number | null, essais = 12) => ({ note, erreur: note == null ? null : 0.4, essais, niveaux: {}, coupees: 0, duree_s: 60 });
const fiche = (modele: string, note: number | null, p: Partial<BancFicheDTO> = {}): BancFicheDTO => ({
  modele, note, erreur: note == null ? null : 0.3, competences: { code: comp(note, note == null ? 0 : 12) }, vitesse: note == null ? null : 40,
  le: note == null ? null : Date.now() / 1000, a_remesurer: false, cas: [0, 0], fenetre: 131072, vram_gb: 13.5, ...p,
});
const passe = (p: Partial<BancPasseDTO>): BancPasseDTO => ({
  id: "banc_1", genre: "duel", role: "code", modeles: ["alpha", "beta"], options: {}, statut: "terminee", message: "",
  resultat: { duel: { epreuves: 30, reussies: [12, 22], seul: [1, 11], preuve: 40, gagnant: 1 } }, cree_le: 1, commence_le: 2, fini_le: 3, ...p,
});
const vue = (p: Partial<BancVueDTO> = {}): BancVueDTO => ({
  roles: [{ role: "code", competences: ["code"], titulaire: fiche("alpha", 2), candidats: [fiche("beta", 4)], conseil: { etat: "mieux", modele: "beta" } }],
  competences: { code: "Code" }, modeles: ["alpha", "beta", "gamma"], passes: [], cas: [], active: null, nuit: [0, 4.5], ...p,
});

let appels: { url: string; method: string; body: string }[] = [];
function montrer(v: BancVueDTO, refus?: { url: string; statut: number; detail: string }) {
  appels = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const chemin = String(url).replace(/^.*\/api\/v1/, "");
    appels.push({ url: chemin, method: init?.method ?? "GET", body: String(init?.body ?? "") });
    if (refus && chemin.startsWith(refus.url)) return new Response(JSON.stringify({ detail: refus.detail }), { status: refus.statut });
    return new Response(JSON.stringify(chemin === "/banc" ? v : { id: "x", reponses: [] }), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><BancRoles /></QueryClientProvider>);
}
const envoye = (url: string) => appels.filter((a) => a.method === "POST" && a.url === url).map((a) => JSON.parse(a.body));

describe("BancRoles", () => {
  beforeEach(() => { vi.unstubAllGlobals(); });

  it("dit « jamais mesuré », jamais zéro", async () => {
    montrer(vue({ roles: [{ role: "code", competences: ["code"], titulaire: fiche("alpha", null), candidats: [] }] }));
    expect(await screen.findByTestId("banc-role-code")).toHaveTextContent("jamais mesuré");
    expect(screen.getByTestId("banc-role-code")).not.toHaveTextContent(/\b0\b/);
  });

  it("annonce le conseil du serveur, le même que dans « Rôles »", async () => {
    // Deux règles côte à côte nommaient deux modèles différents pour le même rôle (2026-12-27).
    const r = { role: "code", competences: ["code"], titulaire: fiche("alpha", 2), candidats: [fiche("beta", 6), fiche("gamma", 5.8)] };
    montrer(vue({ roles: [{ ...r, conseil: { etat: "mieux", modele: "gamma" } }] }));
    expect(await screen.findByTestId("banc-role-code")).toHaveTextContent("gamma fait mieux");
  });

  it("lance un duel entre le modèle en place et celui choisi", async () => {
    montrer(vue());
    const carte = await screen.findByTestId("banc-role-code");
    expect(carte).toHaveTextContent("fait mieux");
    fireEvent.click(within(carte).getAllByRole("button")[0]!);
    fireEvent.change(screen.getByLabelText("L'opposer à"), { target: { value: "gamma" } });
    fireEvent.click(screen.getByLabelText("Cette nuit, fini avant 4 h 30"));
    fireEvent.click(screen.getByRole("button", { name: "Lancer le duel" }));
    await waitFor(() => expect(envoye("/banc/mesures")).toEqual([{ genre: "duel", role: "code", nuit: true, modeles: ["alpha", "gamma"] }]));
  });

  it("montre pourquoi une mesure est refusée", async () => {
    montrer(vue(), { url: "/banc/mesures", statut: 422, detail: "cette mesure est déjà dans la file" });
    fireEvent.click(within(await screen.findByTestId("banc-role-code")).getAllByRole("button")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Compléter le modèle en place" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pas lancé : cette mesure est déjà dans la file");
  });

  it("ne change un rôle qu'après confirmation", async () => {
    montrer(vue({ passes: [passe({})] }));
    fireEvent.click(await screen.findByRole("button", { name: /Mesures passées/ }));
    fireEvent.click(screen.getByRole("button", { name: "Mettre à ce rôle" }));
    expect(envoye("/banc/appliquer")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Confirmer" }));
    await waitFor(() => expect(envoye("/banc/appliquer")).toEqual([{ role: "code", modele: "beta" }]));
  });

  it("arrête la mesure en cours et ajoute un cas réel", async () => {
    montrer(vue({ active: { id: "banc_9", genre: "duel", role: "code", modeles: ["alpha", "beta"], modele: "beta", epreuve: "Code, niveau 3", faites: 4, gardees: 0, debut: 1 } }));
    fireEvent.click(await screen.findByRole("button", { name: "Arrêter" }));
    await waitFor(() => expect(envoye("/banc/mesures/banc_9/arreter")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: /Tes propres épreuves/ }));
    expect(screen.getByRole("button", { name: "Ajouter l'épreuve" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("La question posée"), { target: { value: "Quelle heure ?" } });
    fireEvent.change(screen.getByLabelText(/doit contenir/), { target: { value: "midi\n\n12 h" } });
    fireEvent.click(screen.getByRole("button", { name: "Ajouter l'épreuve" }));
    await waitFor(() => expect(envoye("/banc/cas")).toEqual([{ question: "Quelle heure ?", attendus: ["midi", "12 h"], interdits: [] }]));
  });
});

describe("logique du banc", () => {
  it("une égalité se dit et ne propose rien", () => {
    const p = passe({ resultat: { duel: { epreuves: 80, reussies: [40, 41], seul: [5, 6], preuve: 0.4, gagnant: null }, fiches: [fiche("alpha", 3, { vitesse: 80 }), fiche("beta", 3)] } });
    expect(verdict(p)).toMatch(/^Égalité : 40 à 41 sur 80 épreuves ; alpha écrit plus vite/);
    expect(aAppliquer(p, "alpha")).toBeNull();
    expect(aAppliquer(passe({}), "beta")).toBeNull();
  });
  it("une ancienne note se dit à remesurer", () => {
    expect(etatDeFiche(fiche("a", 3, { a_remesurer: true })).texte).toContain("À remesurer");
  });
});

describe("qualités et défauts", () => {
  it("une note d'une autre version du moteur reste, et le dit (Strata 0.2.41 → 0.2.44, 2026-12-29)", () => {
    const f = fiche("a", 3, { versions: ["Strata 0.2.41"], version_servie: "Strata 0.2.44", autre_version: true });
    expect(etatDeFiche(f).texte).not.toContain("remesurer");
    expect(avisVersion(f)).toBe("Bancs faits avec Strata 0.2.41 ; ce modèle tourne aujourd'hui avec Strata 0.2.44.");
    expect(avisVersion(fiche("a", 3))).toBe("");
  });
  const profil = (modele: string, notes: Record<string, number>) => ({ modele, moyenne: 3, vitesse: 40, duree_moyenne_s: 60, a_remesurer: false,
    competences: Object.fromEntries(Object.entries(notes).map(([c, n]) => [c, comp(n)])) });
  const tous = [profil("alpha", { code: 5, outils: 2.4 }), profil("beta", { code: 3, outils: 3.2 }), profil("gamma", { code: 2.8, outils: 1 })];

  it("ne retient que les écarts plus grands que l'incertitude", () => {
    expect(qualites(tous[0], tous)).toEqual({ forts: ["code"], faibles: [] });
    expect(qualites(tous[2], tous)).toEqual({ forts: [], faibles: ["outils", "code"] });
  });
  it("ne compare pas un modèle seul à un seul autre", () => {
    expect(qualites(tous[0], tous.slice(0, 2))).toEqual({ forts: [], faibles: [] });
  });
  it("montre chaque modèle mesuré, même sans rôle", async () => {
    montrer(vue({ profils: tous, competences: { code: "Code", outils: "Outils et agent" } }));
    const t = await screen.findByRole("region", { name: "Qualités et défauts" });
    expect(within(t).getByText("Fort : code")).toBeInTheDocument();
    expect(within(t).getByText("Faible : outils et agent, code")).toBeInTheDocument();
  });
});
