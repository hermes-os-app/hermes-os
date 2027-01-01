import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach } from "vitest";

/** Le formulaire de lancement commun à Mission et Objectif (2026-10-16) :
 *  la préparation de la demande est une proposition, jamais une réécriture
 *  d'office, et le routage choisi part avec l'exécution. */

const execs = vi.hoisted(() => ({
  create: vi.fn(),
  politique: vi.fn(),
  routage: vi.fn(),
  reglerRoutage: vi.fn(),
  reinitialiserRoutage: vi.fn(),
  preparer: vi.fn(),
}));

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  executionsClient: execs,
  systemClient: {
    diagnosticMission: () => Promise.resolve({ sondes: [] }),
    models: () => Promise.resolve({ models: [{ tag: "qwen3.5:9b-128k", roles: ["standard"] }], roles: [], loaded_count: 0, roles_sans_modele: [] }),
  },
  plannerClient: { templates: () => Promise.resolve([]) },
  projectsClient: { list: () => Promise.resolve([]) },
}));
vi.mock("@/hooks/use-api", () => ({ useProjects: () => ({ data: [], isLoading: false }) }));

import { Preflight } from "./preflight";

const POLITIQUE = { strategie: "local_d_abord", repli_local: true, types_cloud: ["reasoning"], complexite_min: 0.8, contexte_min: 0, modele_cloud: "" };

function rendre(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  execs.politique.mockResolvedValue({ routage: "auto", modele_impose: "", cloud_disponible: true, local_strict: false,
    harnais_agent: true, budget_tour_agent_s: 600, budget_mission_defaut_s: 3600, niveau_autonomie: "full",
    parallelisme: "x", strategie_routage: "local_d_abord", repli_local: true });
  execs.routage.mockResolvedValue({ politique: POLITIQUE, defauts: POLITIQUE,
    strategies: ["local_uniquement", "local_d_abord", "hybride", "cloud_d_abord"], types_tache: ["reasoning", "analysis"],
    cloud: { ouvert: true, raison: "", modeles: [{ id: "openrouter:x/y:free", nom: "X Y (free)", contexte: 131072 }] } });
  execs.create.mockResolvedValue({ id: "m1" });
});
afterEach(cleanup);

const zone = () => screen.getByPlaceholderText(/accomplir la mission|objectif poursuivre/) as HTMLTextAreaElement;

describe("Preflight", () => {
  it("Structurer propose une version préparée ; Appliquer seulement la remplace", async () => {
    execs.preparer.mockResolvedValue({ mode: "mission", texte: "Faire X.\n\nCritères de réussite :\n- X existe",
      sections: {}, manques: ["Aucun projet de travail : sans dossier, rien ne se vérifie sur le disque."], deja_structuree: false });
    rendre(<Preflight mode="mission" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.change(zone(), { target: { value: "faire x" } });
    fireEvent.click(screen.getByRole("button", { name: /Structurer la demande/ }));
    await screen.findByTestId("proposition-preparee");
    expect(execs.preparer).toHaveBeenCalledWith({ mode: "mission", texte: "faire x", projet_id: undefined });
    expect(zone().value).toBe("faire x"); // rien d'office
    expect(screen.getByTestId("manques").textContent).toContain("Aucun projet");
    fireEvent.click(screen.getByRole("button", { name: "Appliquer" }));
    expect(zone().value).toBe("Faire X.\n\nCritères de réussite :\n- X existe");
  });

  it("Garder l'original ferme la proposition sans toucher à la demande", async () => {
    execs.preparer.mockResolvedValue({ mode: "objectif", texte: "Y.", sections: {}, manques: [], deja_structuree: false });
    rendre(<Preflight mode="objectif" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.change(zone(), { target: { value: "y" } });
    fireEvent.click(screen.getByRole("button", { name: /Structurer la demande/ }));
    await screen.findByTestId("proposition-preparee");
    fireEvent.click(screen.getByRole("button", { name: /Garder l.original/ }));
    expect(screen.queryByTestId("proposition-preparee")).toBeNull();
    expect(zone().value).toBe("y");
  });

  it("l'aide affiche le mode opératoire du mode choisi", () => {
    rendre(<Preflight mode="objectif" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Mode opératoire" }));
    expect(screen.getByRole("tooltip").textContent).toContain("Conditions d'arrêt");
  });

  it("une erreur de préparation est dite, la demande reste", async () => {
    execs.preparer.mockRejectedValue(new Error("la demande est vide"));
    rendre(<Preflight mode="mission" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.change(zone(), { target: { value: "z" } });
    fireEvent.click(screen.getByRole("button", { name: /Structurer la demande/ }));
    await screen.findByText("la demande est vide");
    expect(zone().value).toBe("z");
  });

  it("le routage choisi part avec l'exécution, et rien quand on garde la politique", async () => {
    rendre(<Preflight mode="objectif" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.change(zone(), { target: { value: "objectif a" } });
    fireEvent.click(screen.getByRole("button", { name: /Lancer l'objectif/ }));
    await waitFor(() => expect(execs.create).toHaveBeenCalledTimes(1));
    expect(execs.create.mock.calls[0][0].routage).toBeUndefined();

    await screen.findByRole("option", { name: "X Y (free)" });
    fireEvent.change(screen.getByLabelText("Modèle de l'exécution"), { target: { value: "openrouter:x/y:free" } });
    fireEvent.change(screen.getByLabelText("Stratégie de routage"), { target: { value: "cloud_d_abord" } });
    fireEvent.click(screen.getByRole("button", { name: /Lancer l'objectif/ }));
    await waitFor(() => expect(execs.create).toHaveBeenCalledTimes(2));
    expect(execs.create.mock.calls[1][0].routage).toEqual({ strategie: "cloud_d_abord", modele: "openrouter:x/y:free" });
  });

  it("les modèles proposés sont ceux que la machine sert et le cloud ouvert", async () => {
    rendre(<Preflight mode="mission" onCree={() => {}} onAnnuler={() => {}} />);
    expect(await screen.findByRole("option", { name: "qwen3.5:9b-128k" })).toBeTruthy();
    expect(await screen.findByRole("option", { name: "X Y (free)" })).toBeTruthy();
  });

  it("la politique se règle et s'enregistre", async () => {
    execs.reglerRoutage.mockResolvedValue({ politique: { ...POLITIQUE, strategie: "hybride" } });
    rendre(<Preflight mode="mission" onCree={() => {}} onAnnuler={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Politique de routage" }));
    fireEvent.change(screen.getByLabelText("Stratégie par défaut"), { target: { value: "hybride" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /Reprendre en local/ }));
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(execs.reglerRoutage).toHaveBeenCalled());
    expect(execs.reglerRoutage.mock.calls[0][0]).toMatchObject({ strategie: "hybride", repli_local: false });
  });
});
