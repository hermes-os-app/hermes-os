/**
 * Neural Core (refonte Braise) — la sélection, l'inspecteur et le filtre par
 * famille sont partagés par les trois lectures du graphe ; une entité sans
 * date reste « non mesurée », jamais présentée comme dormante.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render as rendre, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const setActiveView = vi.fn();
const vide = { data: undefined, isLoading: false, isError: false, error: null };
vi.mock("@/hooks/use-store", () => ({
  useCockpitStore: (sel: (s: unknown) => unknown) => sel({ liveEvents: [], setActiveView }),
}));
vi.mock("@/hooks/use-api", () => ({
  useKnowledgeEtat: () => ({ data: { vaults: [{ id: "v1", chemin: "/coffre" }] } }),
  useMemoryCycle: () => ({ mutate: vi.fn(), isPending: false }),
  useKnowledgeGraph: () => ({ ...vide, refetch: async () => ({}), data: {
    nodes: [
      { id: "routine:b", type: "ROUTINE", label: "Briefing quotidien", metadata: { dernier: new Date().toISOString() } },
      { id: "model:s", type: "MODEL", label: "Saluki 27B", metadata: {} },
    ],
    edges: [{ source: "routine:b", target: "model:s", relation: "exécute" }] } }),
  useProvenanceNoeud: () => ({ ...vide, data: { id: "routine:b", type: "ROUTINE", label: "Briefing quotidien", proprietes: {}, note: null, cite_par: [] } }),
}));

vi.mock("@/services/client", () => ({ knowledgeClient: { chemin: async () => ({ trouve: true, noeuds: [{ id: "routine:b" }, { id: "model:s" }], aretes: [] }) }, memoryClient: { retenir: vi.fn(async () => ({})), list: async () => [], contradictions: async () => [{ id: "c1", raison: "deux constructeurs", statut: "ouverte", detectee_par: "operateur", detectee_le: "2026-11-14", gagnant_id: null, a: { id: "a", content: "constructeur 27B", etat: "actif", created_at: null, verifie_le: null }, b: { id: "b", content: "constructeur Tiel", etat: "actif", created_at: null, verifie_le: null } }], search: async () => ({ results: [{ id: "r", source: { magasin: "m", node_id: "routine:b" }, score: 0.9, rang: 0 }] }), toi: async () => [], toiDeductions: async () => [], rappel: async () => [], pourquoi: async () => ({ servie: 0, derniere: null, requetes: [], avec: [] }) } }));

import { NeuralView } from "./neural-view";

HTMLCanvasElement.prototype.getContext = (() => null) as never;
vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} unobserve() {} });
const render = (ui: React.ReactElement) => rendre(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
/** La galaxie (canvas) ne se clique pas sous jsdom : on choisit un nœud par la recherche. */
const choisir = (texte: string) => {
  fireEvent.change(screen.getByLabelText("Chercher un astre"), { target: { value: texte } });
  fireEvent.click(screen.getAllByRole("button", { name: texte })[0]!);
};
afterEach(() => { cleanup(); setActiveView.mockReset(); });

describe("Neural Core", () => {
  it("l'inspecteur montre l'activité, les liens et ouvre la vue de l'entité", () => {
    render(<NeuralView />);
    choisir("Briefing quotidien");
    expect(screen.getAllByText(/actif maintenant/).length).toBe(1);
    expect(screen.getByRole("button", { name: /Saluki 27B/ })).toBeInTheDocument(); // lien de l'inspecteur
    expect(screen.getByText(/modèle · exécute/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir dans Hermes" }));
    expect(setActiveView).toHaveBeenCalledWith("cerveau");
  });

  it("une entité sans date n'est pas dite dormante : son activité est non mesurée", () => {
    render(<NeuralView />);
    choisir("Saluki 27B");
    expect(screen.getByText(/activité non mesurée/)).toBeInTheDocument();
  });

  it("masquer une famille retire ses entités de la galaxie", () => {
    render(<NeuralView />);
    expect(screen.getByText(/2 nœuds · 1 liens/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Modèles/ }));
    expect(screen.getByText(/1 nœuds · 0 liens/)).toBeInTheDocument();
  });

  it("une entité qui n'est pas un souvenir épisodique reste en lecture seule", () => {
    render(<NeuralView />);
    choisir("Briefing quotidien");
    expect(screen.getByText(/Lecture seule/)).toBeInTheDocument();
  });

  it("la lentille de rappel allume ce que la vraie recherche rend, présent dans la scène", async () => {
    render(<NeuralView />);
    fireEvent.change(screen.getByLabelText("Lentille de rappel"), { target: { value: "briefing" } });
    fireEvent.keyDown(screen.getByLabelText("Lentille de rappel"), { key: "Enter" });
    expect(await screen.findByText(/1 nœud\(s\) allumé\(s\)/)).toBeInTheDocument();
  });

  it("le chemin entre deux souvenirs : marquer le départ, puis « Chemin jusqu'ici »", async () => {
    render(<NeuralView />);
    choisir("Briefing quotidien");
    fireEvent.click(screen.getByRole("button", { name: "Marquer le départ" }));
    choisir("Saluki 27B");
    fireEvent.click(screen.getByRole("button", { name: "Chemin jusqu'ici" }));
    expect(await screen.findByText(/chemin de 2 nœuds/)).toBeInTheDocument();
  });

  it("« retiens que… » crée un souvenir au lieu de lancer la recherche", async () => {
    render(<NeuralView />);
    fireEvent.change(screen.getByLabelText("Lentille de rappel"), { target: { value: "retiens que le banc finit à 18h" } });
    fireEvent.keyDown(screen.getByLabelText("Lentille de rappel"), { key: "Enter" });
    expect(await screen.findByText("retenu")).toBeInTheDocument();
  });

  it("le bloc « À trancher » et le bouton du détecteur sont dans la vue (régression : le plein cadre les avait retirés)", async () => {
    render(<NeuralView />);
    expect(await screen.findByText("constructeur Tiel")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Chercher les contradictions" })).toBeInTheDocument();
  });
});
