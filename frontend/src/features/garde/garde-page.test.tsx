import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AUTONOMIE } from "./garde.fixtures";
import { cronDe, horaireLisible } from "./garde-noms";
import { GardeView, quandLa } from "./garde-view";
import { HermesAgentView } from "./hermes-agent-view";

let routes: [RegExp, unknown | ((i?: RequestInit) => unknown)][] = [];
const appels: { url: string; methode: string }[] = [];
const repondre = (re: RegExp, r: unknown) => { routes = [[re, r], ...routes]; };
const monter = (ui: React.ReactElement) => render(
  <main><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>{ui}</QueryClientProvider></main>);

const SERVICE = (id: string, label: string, actif: boolean, extra = {}) => ({
  id, label, unit: `${id}.service`, load_state: "loaded", active_state: actif ? "active" : "inactive", sub_state: "", main_pid: null,
  active: actif, controllable: true, optional: false, error: null, ...extra,
});
const DEMANDE = {
  id: "d1", action_type: "shell", description: "L'agent : lancer ls", target_path: null, requesting_agent: "hermes_agent", reason: "lire le dossier",
  status: "pending", task_id: null, project_id: null, created_at: "2026-12-23T09:00:00", resolved_at: null,
};
const constat = (statut: string, titre: string, action = "") => ({ domaine: "modele", sujet: titre, titre, statut, raison: "", action });

/** jsdom n'a pas de matchMedia : sans lui les écrans prennent leur forme large. */
const auTelephone = () => vi.stubGlobal("matchMedia", (q: string) => ({ matches: /max-width: 899px/.test(q), media: q, addEventListener() {}, removeEventListener() {} }));

beforeEach(() => {
  routes = []; appels.length = 0;
  vi.stubGlobal("WebSocket", class { close() {} send() {} });
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    appels.push({ url, methode: init?.method ?? "GET" });
    const r = routes.find(([re]) => re.test(url))?.[1];
    const v = typeof r === "function" ? r(init) : r;
    return v === undefined
      ? { ok: false, status: 404, statusText: "Not Found", json: async () => ({}), text: async () => "absente" }
      : { ok: true, status: 200, statusText: "OK", json: async () => v, text: async () => JSON.stringify(v) };
  }));
  repondre(/\/security\/autonomy$/, AUTONOMIE);
  repondre(/\/security\/approvals$/, [DEMANDE]);
  repondre(/\/system\/runtime-services$/, { services: [SERVICE("backend", "Moteur de Hermes OS", true), SERVICE("comfyui", "ComfyUI, rendus du Studio", false)] });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("La page de la Garde", () => {
  it("ce qui attend une décision est la première carte, avec ses deux réponses", async () => {
    monter(<GardeView />);
    await screen.findByRole("button", { name: /Accorder une fois/ });
    const cartes = [...screen.getByTestId("garde").querySelectorAll(".garde-carte")].map((c) => c.getAttribute("data-testid"));
    expect(cartes[0]).toBe("a-decider");
    expect(within(screen.getByTestId("a-decider")).getByRole("button", { name: /Refuser/ })).toBeEnabled();
    // Regarder la page ne décide de rien.
    expect(appels.filter((a) => a.methode !== "GET")).toEqual([]);
  });

  it("au téléphone, seules la décision et la santé arrivent dépliées", async () => {
    auTelephone();
    monter(<GardeView />);
    await screen.findByRole("button", { name: /Accorder une fois/ });
    const depliees = [...document.querySelectorAll(".garde-plier")].filter((b) => b.getAttribute("aria-expanded") === "true").map((b) => b.querySelector("span")?.textContent);
    expect(depliees).toEqual(["À décider", "Santé"]);
    const services = within(screen.getByTestId("services")).getByRole("button", { name: /Services/ });
    fireEvent.click(services);
    expect(services).toHaveAttribute("aria-expanded", "true");
  });

  it("un service éteint n'est pas compté comme une panne", async () => {
    monter(<GardeView />);
    const carte = screen.getByTestId("services");
    await waitFor(() => expect(carte.textContent).toMatch(/ComfyUI/));
    expect(carte.textContent).not.toMatch(/en panne/);
  });
});

describe("Vérifier Hermes OS", () => {
  const ouvrir = async () => {
    monter(<GardeView />);
    fireEvent.click(screen.getByRole("button", { name: "Vérifier Hermes OS" }));
    return screen.findByTestId("verification-hermes");
  };

  it("un backend d'avant la route demande un redémarrage, il n'affiche pas une panne", async () => {
    const v = await ouvrir();
    await waitFor(() => expect(v.textContent).toMatch(/doit redémarrer une fois/));
    expect(within(v).queryByRole("alert")).toBeNull();
  });

  it("ce qui échoue passe devant, avec ce qu'il faut faire ; ce qui va bien reste plié", async () => {
    repondre(/\/system\/verification-generale$/, { dernier: {
      verifie_a: 1_798_000_000, duree_s: 3.6, bilan: { echec: 1, alerte: 1, ok: 1 },
      constats: [constat("ok", "Base des missions lisible"), constat("alerte", "Une unité à regarder"), constat("echec", "Fichier du modèle introuvable", "Remets le fichier à sa place.")],
    } });
    const v = await ouvrir();
    await waitFor(() => expect(v.textContent).toMatch(/À réparer.*Fichier du modèle introuvable.*À faire : Remets le fichier à sa place\..*À surveiller.*Une unité à regarder/));
    expect(v.textContent).not.toMatch(/Base des missions lisible/);
  });
});

describe("Hermes Agent au téléphone", () => {
  it("la frise de soixante heures devient une liste lisible", async () => {
    auTelephone();
    const dansUneHeure = new Date(Date.now() + 3_600_000).toISOString();
    repondre(/\/bridge\/agent\/routines$/, { disponible: true, erreur: null, elements: [{
      id: "r1", nom: "Briefing quotidien", horaire: "0 5 * * *", consigne: "c", active: true, etat: "scheduled", suspendue_pour: null,
      prochain: dansUneHeure, dernier: null, dernier_statut: null, derniere_erreur: null, approbation: "approuvee", ecart: "", genre: "briefing" }], ticker: { actif: true, en_cours: false, dernier_passage: null, erreur: null, passages: [] } });
    monter(<HermesAgentView />);
    expect((await screen.findByTestId("liste-de-vie")).textContent).toMatch(/prochain passage/);
    expect(screen.queryByTestId("frise")).toBeNull();
  });

  it("le formulaire de routine nomme chaque champ sans son texte d'exemple", async () => {
    repondre(/\/bridge\/agent\/routines$/, { disponible: true, erreur: null, elements: [], ticker: { actif: true, en_cours: false, dernier_passage: null, erreur: null, passages: [] } });
    monter(<HermesAgentView />);
    fireEvent.click(await screen.findByRole("button", { name: /Nouvelle routine/ }));
    for (const nom of ["Nom", "Heure", "Ce que l'agent doit faire"]) expect(screen.getByLabelText(nom)).toBeInTheDocument();
  });
});

describe("Les horaires se lisent", () => {
  it("un horaire cron simple devient une phrase, un horaire inconnu reste montré tel quel", () => {
    expect(horaireLisible("0 5 * * *")).toBe("tous les jours à 05:00");
    expect(horaireLisible("30 18 1 * *")).toBe("horaire 30 18 1 * *");
    expect(horaireLisible(null)).toBe("horaire inconnu");
    expect(cronDe("07:30", "1-5")).toBe("30 7 * * 1-5");
  });
  it("la prochaine routine se dit en jour, pas en compte à rebours", () => {
    const midi = new Date(2026, 11, 23, 12, 0);
    expect(quandLa(new Date(2026, 11, 23, 18, 0).toISOString(), midi)).toBe("aujourd'hui à 18:00");
    expect(quandLa(new Date(2026, 11, 24, 5, 0).toISOString(), midi)).toBe("demain à 05:00");
    expect(quandLa("bientôt", midi)).toBe("bientôt");
  });
});
