import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ModelesView } from "./modeles-view";
import { RolesView } from "./roles-view";
import { ArsenalView } from "./arsenal-nuee";
import { useCockpitStore } from "@/hooks/use-store";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

const gio = 1024 ** 3;
const modele = (tag: string, p: Record<string, unknown> = {}) => ({
  tag, gguf: `${tag}.gguf`, roles: ["code"], loaded: false, context_max: 65536, context_native: 65536, vram_gb: 10,
  vision: false, kv_default: { ctk: "f16", ctv: "f16" }, kv_applied: { ctk: "q4_0", ctv: "q4_0" },
  thinking_control: "switch", reasoning_efforts: null, reasoning_budget_max: null, note: null,
  num_ctx_applied: 65536, num_ctx_override: null, extra_args_default: [], extra_args_applied: [],
  extra_args_override: null, label: null, reflexion: null, ...p,
});

const appels: { url: string; method: string; body: string }[] = [];
function brancher(routes: Record<string, unknown>) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const chemin = String(url).replace(/^.*\/api\/v1/, "");
    appels.push({ url: chemin, method: init?.method ?? "GET", body: String(init?.body ?? "") });
    const cle = Object.keys(routes).find((k) => chemin.startsWith(k));
    if (!cle) return new Response(JSON.stringify({}), { status: 404 });
    return new Response(JSON.stringify(routes[cle]), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
}
function rendre(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}
afterEach(() => { appels.length = 0; vi.unstubAllGlobals(); });

describe("Arsenal › Modèles", () => {
  it("le modèle chargé se décharge par la route réelle, et un modèle rangé ne montre pas de faux « Charger »", async () => {
    brancher({
      "/system/models": { models: [modele("saluki", { loaded: true }), modele("autre")], roles: [], loaded_count: 1, roles_sans_modele: [] },
      "/runtime/resources/loaded-models": { success: true, models: [] },
      "/runtime/resources/unload": { success: true, model: "saluki" },
      "/runtime/resources": { gpu: { name: "RX", vram_total_bytes: 16 * gio, vram_used_bytes: 8 * gio, vram_free_bytes: 8 * gio, available: true, occupation_mesuree: true } },
      "/models/cloud": { success: true, configured: false, authorized: false, message: "" },
      "/models": { success: true, data: { total_models: 2, total_runs: 7, average_success_rate: null, models: [] } },
    });
    rendre(<ModelesView />);
    const fiche = await screen.findByTestId("fiche-modele");
    expect(fiche).toHaveTextContent("Chargé sur la carte");
    fireEvent.click(await screen.findByRole("button", { name: "Décharger" }));
    await waitFor(() => expect(appels.some((a) => a.url === "/runtime/resources/unload" && a.method === "POST" && a.body.includes("saluki"))).toBe(true));
    // L'autre modèle : aucune commande de chargement, même grisée (contrat d'avant le 2026-12-23), et la raison est dite.
    fireEvent.click(screen.getByRole("button", { name: /^autre/ }));
    expect(await screen.findByText(/se charge tout seul à la première demande/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Charger/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Décharger" })).toBeNull();
  });

  it("la fiche dit la lecture et l'écriture mesurées, et « non mesurée » sinon (13 modèles sur 18 sans vitesse, 2026-12-27)", async () => {
    brancher({
      "/system/models": { models: [{ ...modele("a"), vitesse: { lecture: 1370, code: 69, texte: 63, le: "2026-12-24" } }, modele("b")], roles: [], loaded_count: 0, roles_sans_modele: [] },
      "/models": { success: true, data: { models: [{ id: "a", tps: 6.1 }] } },
    });
    rendre(<ModelesView />);
    fireEvent.click(await screen.findByRole("button", { name: /^a\s?10,0/ }));
    const fiche = await screen.findByTestId("fiche-modele");
    expect(fiche).toHaveTextContent(/1\s?370 jetons\/s/);
    expect(fiche).toHaveTextContent("69 jetons/s");
    expect(fiche).toHaveTextContent("mesurées le 24/12/2026");
    expect(fiche).toHaveTextContent("En texte simple : 63 jetons/s");
    fireEvent.click(screen.getByRole("button", { name: /^b\s?10,0/ }));
    expect(await screen.findByTestId("fiche-modele")).toHaveTextContent("Écriturenon mesurée");
  });

  it("flotte injoignable : message d'erreur, pas de tableau vide muet", async () => {
    brancher({});
    rendre(<ModelesView />);
    expect(await screen.findByText(/injoignable/)).toBeInTheDocument();
  });
});


const note = (modele: string, n: number | null, p: Record<string, unknown> = {}) => ({ modele, note: n, erreur: n == null ? null : 0.4, vitesse: 40, competences: {}, a_remesurer: false, ...p });
const roleServi = (role: string, model: string, p: Record<string, unknown> = {}) => ({
  role, tier: null, description: "", model, model_defaut: "a", override: model !== "a", num_ctx: 65536, reasoning_effort: null, reassignable: true, candidats: ["a", "b", "c"], ...p });
const vueBanc = (p: Record<string, unknown> = {}) => ({
  roles: [{ role: "code", competences: ["code", "outils"], titulaire: note("a", 4), candidats: [note("b", 7)], conseil: { etat: "mieux", modele: "b" } }],
  competences: { code: "Code", outils: "Outils" }, modeles: ["a", "b"], passes: [], cas: [], active: null, nuit: [0, 4.5], profils: [], agent: { a: true, b: null }, reste: { a: [], b: ["code", "outils"] }, ...p });
const flotte = { models: [modele("a", { loaded: true, vitesse: { lecture: 400, code: 31, le: "2026-12-24" } }), modele("b", { vram_gb: 14, vitesse: { lecture: 300, code: 38, le: "2026-12-24" } })], roles: [], loaded_count: 1, roles_sans_modele: [] };

describe("Arsenal › Rôles", () => {
  const routes = (p: Record<string, unknown> = {}) => ({
    "/system/roles": { roles: [roleServi("code", "a")], historique: [] }, "/system/models": flotte, "/banc": vueBanc(), "/factory/roles/modeles": { roles: [] }, ...p });

  it("met note, vitesse et mémoire côte à côte dans le conseil", async () => {
    brancher(routes());
    rendre(<RolesView />);
    const c = await screen.findByTestId("conseil-code");
    await waitFor(() => expect(c).toHaveTextContent("b : 7,0 ± 0,4, écrit à 38/s contre 31, 14,0 Gio contre 10,0."));
    expect(screen.getByTestId("note-code")).toHaveTextContent("4,0 ± 0,4");
  });

  it("un modèle pas entièrement mesuré n'est pas dit battu", async () => {
    // La première maquette annonçait dix meilleurs choix, dont sept contre un modèle sans toutes ses notes (2026-12-27).
    const r = { ...vueBanc().roles[0], titulaire: note("a", null, { competences: { code: { note: 4 } } }), conseil: { etat: "a_mesurer", modele: "b" } };
    brancher(routes({ "/banc": vueBanc({ roles: [r] }) }));
    rendre(<RolesView />);
    await waitFor(() => expect(screen.getByTestId("conseil-code")).toHaveTextContent("a à mesurer d'abord. Meilleure note pour l'instant : b, 7,0."));
    expect(screen.getByTestId("note-code")).toHaveTextContent("1 sur 2 mesurée");
  });

  it("change un rôle seulement après confirmation, et prévient si les outils n'ont jamais été essayés", async () => {
    const r = { ...vueBanc().roles[0], role: "code_agentic" };
    brancher(routes({ "/system/roles": { roles: [roleServi("code_agentic", "a")], historique: [] }, "/banc": vueBanc({ roles: [r] }) }));
    rendre(<RolesView />);
    fireEvent.click(await screen.findByRole("button", { name: /^Choisir le modèle de/ }));
    const f = await screen.findByRole("dialog");
    expect(within(f).getAllByText(/outils de l'agent jamais essayés/).length).toBeGreaterThan(0);
    fireEvent.click(within(f).getByRole("button", { name: "Choisir b" }));
    expect(appels.some((a) => a.method === "POST")).toBe(false);
    fireEvent.click(within(f).getByRole("button", { name: "Confirmer" }));
    await waitFor(() => expect(appels.some((a) => a.url === "/system/roles/code_agentic" && a.method === "POST" && a.body.includes('"b"'))).toBe(true));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("l'historique ne défait que le dernier changement d'un rôle", async () => {
    brancher(routes({ "/system/roles": { roles: [roleServi("code", "b")], historique: [{ role: "code", avant: "c", apres: "b", le: 1798370000 }, { role: "code", avant: "a", apres: "c", le: 1798300000 }] } }));
    rendre(<RolesView />);
    const h = await screen.findByRole("region", { name: "Historique des rôles" });
    const boutons = await within(h).findAllByRole("button");
    expect(boutons).toHaveLength(1);
    fireEvent.click(boutons[0]);
    await waitFor(() => expect(appels.some((a) => a.url === "/system/roles/code" && a.body.includes('"c"'))).toBe(true));
  });

  it("sans les notes du banc, les rôles restent réglables et rien n'est inventé", async () => {
    const { "/banc": _banc, ...sans } = routes();
    brancher(sans);
    rendre(<RolesView />);
    expect(await screen.findByText(/Les notes ne se lisent pas/)).toBeInTheDocument();
    expect(screen.getByTestId("note-code")).toHaveTextContent("—");
    expect(screen.getByRole("button", { name: /^Choisir le modèle de/ })).toBeEnabled();
  });
});

describe("L'Arsenal en nuée", () => {
  const routes = { "/system/roles": { roles: [roleServi("code", "a")], historique: [] }, "/system/models": flotte, "/banc": vueBanc(), "/runtime/resources": {}, "/factory/roles/modeles": { roles: [] } };

  it("dit d'abord ce qui est chargé et ce que le banc conseille", async () => {
    useCockpitStore.setState({ activeView: "models" });
    brancher(routes);
    rendre(<ArsenalView />);
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("a est sur la carte. 1 rôle a mieux."));
  });

  it.each([["roles", "Rôles"], ["bancs", "Bancs"], ["catalogue", "Catalogue"], ["candidats", "Catalogue"], ["capacites", "Le reste"], ["agents", "Le reste"], ["models", "Modèles"]])("l'ancienne adresse « %s » mène encore au bon endroit", (vue, onglet) => {
    useCockpitStore.setState({ activeView: vue });
    brancher(routes);
    rendre(<ArsenalView />);
    expect(screen.getByRole("tab", { selected: true })).toHaveTextContent(onglet);
  });

  it("les bancs de la nuit partent avec les modèles cochés, et seulement au clic", async () => {
    useCockpitStore.setState({ activeView: "bancs" });
    brancher({ "/banc/nuit": { ids: ["x"] }, ...routes });
    rendre(<ArsenalView />);
    const bouton = await screen.findByRole("button", { name: "Lancer 1 modèle cette nuit" });
    expect(screen.getByText("toutes les notes, essai des outils de l'agent".replace("toutes les notes", "outils, code"))).toBeInTheDocument();
    expect(appels.some((a) => a.method === "POST")).toBe(false);
    fireEvent.click(bouton);
    await waitFor(() => expect(appels.find((a) => a.url === "/banc/nuit")?.body).toBe('{"modeles":["b"]}'));
  });
});
