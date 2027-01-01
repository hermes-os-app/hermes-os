/**
 * Mises à jour : l'écran affiche les raisons de refus du backend sans les
 * recalculer, confirme avant d'agir, et l'avis ne revient pas pour une
 * version déjà écartée.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { majClient, type EtatComposantMaj, type VueMaj } from "@/services/client";
import { traduire } from "@/components/notifications-legeres";
import { AvisMisesAJour, MisesAJour, messageErreur } from "./mises-a-jour";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  majClient: { etat: vi.fn(), verifier: vi.fn(), appliquer: vi.fn(), canal: vi.fn(), revenirLlamacpp: vi.fn() },
}));

// jsdom n'expose pas `localStorage` ici (même contournement que
// dashboard-view.navigation.test.tsx) : un stockage en mémoire.
const memoire = new Map<string, string>();
Object.defineProperty(window, "localStorage", {
  configurable: true,
  value: {
    getItem: (k: string) => memoire.get(k) ?? null,
    setItem: (k: string, v: string) => void memoire.set(k, v),
    removeItem: (k: string) => void memoire.delete(k),
    clear: () => memoire.clear(),
  },
});

const composant = (o: Partial<EtatComposantMaj> & Pick<EtatComposantMaj, "id" | "nom">): EtatComposantMaj => ({
  installee: "", disponible: "", a_jour: true, details: [], bloque: "", erreur: "", verifie_le: Date.now() / 1000, ...o,
});

const vue = (o: Partial<VueMaj> = {}): VueMaj => ({
  verification: { le: Date.now() / 1000, composants: {
    hermes_os: composant({ id: "hermes_os", nom: "Hermes OS", installee: "1.0.0", disponible: "1.0.0", a_jour: true }),
    hermes_agent: composant({ id: "hermes_agent", nom: "Hermes Agent", installee: "v2026.9.24", disponible: "v2026.10.2", a_jour: false }),
    llamacpp: composant({ id: "llamacpp", nom: "llama.cpp", installee: "v0.4.0-dev", disponible: "v0.7.0", a_jour: false }),
  } },
  operation: null, historique: [], bloquants: [], llamacpp_precedent: false, intervalle_s: 86400, ...o,
});

const monter = (ui: React.ReactNode) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); });
afterEach(cleanup);

describe("MisesAJour", () => {
  it("installé par le .exe : un seul composant, et le canal se choisit", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue({ canal: "stable" }));
    vi.mocked(majClient.canal).mockResolvedValue(vue({ canal: "essai" }));
    monter(<MisesAJour />);
    const choix = await screen.findByLabelText("Versions proposées");
    expect(screen.queryByTestId("maj-llamacpp")).toBeNull();
    fireEvent.change(choix, { target: { value: "essai" } });
    await waitFor(() => expect(majClient.canal).toHaveBeenCalledWith("essai"));
    await waitFor(() => expect((choix as HTMLSelectElement).value).toBe("essai"));
  });

  it("ailleurs que chez l'auteur : Hermes OS seul, et la raison", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue({ peut_publier: false }));
    monter(<MisesAJour />);
    await screen.findByText(/versions essayées ensemble/);
    expect(screen.getByTestId("maj-hermes_os")).toBeTruthy();
    expect(screen.queryByTestId("maj-strata")).toBeNull();
    expect(screen.queryByTestId("maj-hermes_agent")).toBeNull();
  });

  it("Obsidian est annoncé sans bouton : le système l'installe", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue({ peut_publier: true, verification: { le: 1, composants: {
      obsidian: composant({ id: "obsidian", nom: "Obsidian", installee: "1.15.1", disponible: "1.16.2", a_jour: false, annonce: true }) } } }));
    monter(<MisesAJour />);
    await screen.findByText(/1\.16\.2/);
    expect(screen.queryByRole("button", { name: "Mettre à jour Obsidian" })).toBeNull();
    expect(screen.getByText(/Rien à installer/)).toBeTruthy();
  });

  it("confirme avant d'agir, dans l'ordre, avec les conséquences", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue());
    vi.mocked(majClient.appliquer).mockResolvedValue(vue());
    monter(<MisesAJour />);
    fireEvent.click(await screen.findByRole("button", { name: "Tout mettre à jour (2)" }));
    const dialogue = screen.getByRole("dialog", { name: "Confirmer la mise à jour" });
    expect(dialogue.textContent).toMatch(/Hermes Agent.*llama\.cpp/);
    expect(dialogue.textContent).toContain("environ 25 min de compilation");
    expect(majClient.appliquer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirmer" }));
    await waitFor(() => expect(majClient.appliquer).toHaveBeenCalledWith(["hermes_agent", "llamacpp"]));
  });

  it("affiche les raisons de refus du backend et désactive l'action", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue({ bloquants: ["une campagne de qualification tourne"] }));
    monter(<MisesAJour />);
    expect(await screen.findByText(/une campagne de qualification tourne/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tout mettre à jour (2)" })).toBeDisabled();
  });

  it("un composant bloqué dit pourquoi et ne propose pas de bouton", async () => {
    const v = vue();
    v.verification.composants.hermes_agent.bloque = "checkout modifié";
    vi.mocked(majClient.etat).mockResolvedValue(v);
    monter(<MisesAJour />);
    expect(await screen.findByText("Bloqué : checkout modifié")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tout mettre à jour (1)" })).toBeInTheDocument();
  });

  it("une version illisible n'est jamais affichée « à jour »", async () => {
    const v = vue();
    v.verification.composants.llamacpp = composant({ id: "llamacpp", nom: "llama.cpp", installee: "inconnue", a_jour: null });
    vi.mocked(majClient.etat).mockResolvedValue(v);
    monter(<MisesAJour />);
    await waitFor(() => expect(screen.getByTestId("maj-llamacpp").textContent).toContain("version inconnue"));
    expect(screen.getByTestId("maj-llamacpp").textContent).not.toMatch(/à jour/i);
  });
});

describe("AvisMisesAJour", () => {
  it("signale une version une fois ; « Plus tard » l'écarte durablement", async () => {
    vi.mocked(majClient.etat).mockResolvedValue(vue());
    const { unmount } = monter(<AvisMisesAJour />);
    expect(await screen.findByText("2 mises à jour disponibles")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Plus tard" }));
    expect(screen.queryByTestId("avis-maj")).toBeNull();
    unmount();
    monter(<AvisMisesAJour />);
    await waitFor(() => expect(majClient.etat).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId("avis-maj")).toBeNull();
  });

  it("une nouvelle version d'un composant déjà écarté est signalée à nouveau", async () => {
    localStorage.setItem("hermes-maj-signalees", JSON.stringify(["hermes_agent@v2026.10.2", "llamacpp@v0.6.0"]));
    vi.mocked(majClient.etat).mockResolvedValue(vue());
    monter(<AvisMisesAJour />);
    expect(await screen.findByText("Mise à jour disponible")).toBeInTheDocument();
    expect(screen.getByTestId("avis-maj").textContent).toContain("llama.cpp v0.4.0-dev → v0.7.0");
  });
});

it("le détail d'un 409 est lu, pas le corps brut", () => {
  expect(messageErreur(new Error('409 Conflict: {"detail":"une campagne tourne"}'))).toBe("une campagne tourne");
});

it("le résultat d'une mise à jour devient une notification", () => {
  const n = traduire({ id: "1", type: "maj.composant", payload: { composant: "llamacpp", etat: "echoue", message: "débit en recul" } } as never);
  expect(n).toMatchObject({ titre: "Mise à jour de llama.cpp en échec", corps: "débit en recul", ton: "erreur" });
});
