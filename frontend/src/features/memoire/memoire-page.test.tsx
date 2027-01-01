/**
 * Mémoire en une page (refonte du 2026-12-24) : la galaxie et quatre volets, un seul ouvert à la fois. Ce que la page
 * garantit, c'est que chaque fonction y figure une seule fois, qu'un ancien lien ouvre son volet, qu'un volet jamais
 * ouvert ne charge rien, et qu'un rappel cliqué plus bas allume son astre dans la galaxie.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { useCockpitStore } from "@/hooks/use-store";
import { ALIAS_VUES } from "@/components/nav-model";

vi.mock("./neural-view", () => ({
  NeuralView: ({ decisions, cible }: { decisions?: boolean; cible?: { id: string } | null }) => (
    <div data-testid="galaxie">{decisions === false ? "sans décisions" : "avec décisions"} · {cible?.id ?? "aucune cible"}</div>
  ),
}));
vi.mock("./explorer-view", () => ({ ExplorerView: () => <div>explorer</div> }));
vi.mock("./journal-view", () => ({ JournalView: () => <div>journal</div> }));
vi.mock("./sources-view", () => ({ SourcesView: () => <div>sources</div> }));
vi.mock("./sante-view", () => ({ SanteMemoireView: ({ partie }: { partie?: string }) => <div>santé {partie}</div> }));
vi.mock("./a-trancher", () => ({ ATrancher: () => <section aria-label="À trancher">à trancher</section> }));
vi.mock("./toi-rappel", () => ({
  CaRevient: ({ onChoisir }: { onChoisir: (id: string) => void }) => (
    <button type="button" onClick={() => onChoisir("memory:long:m1")}>rappel m1</button>
  ),
}));
vi.mock("@/hooks/use-api", () => ({ useMemoryList: () => ({ data: [{ id: "q", en_quarantaine: true }] }) }));
vi.mock("@/services/client", () => ({ memoryClient: { contradictions: async () => [], rappel: async () => [] } }));

import { FIGURES, projeter } from "./constellation-volet";
import { MemoirePage } from "./memoire-page";

const rendre = (ui: ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  useCockpitStore.setState({ activeViewParam: null });
});

describe("Mémoire en volets", () => {
  it("garde la galaxie puis les quatre volets, dans l'ordre", () => {
    const { container } = rendre(<MemoirePage />);
    expect([...container.querySelectorAll("[data-couche]")].map((e) => e.getAttribute("data-couche")))
      .toEqual(["ciel", "a-toi", "savoir", "journal", "machines"]);
  });

  it("« À trancher » n'apparaît qu'une fois : dans la surface, pas dans l'inspecteur de la galaxie", () => {
    rendre(<MemoirePage />);
    expect(screen.getAllByLabelText("À trancher")).toHaveLength(1);
    expect(screen.getByTestId("galaxie").textContent).toContain("sans décisions");
    expect(screen.getByText("santé decisions")).toBeTruthy();
  });

  it("un volet ne se charge qu'à l'ouverture, un seul se voit, et un volet quitté garde son état", () => {
    rendre(<MemoirePage />);
    expect(screen.queryByText("explorer")).toBeNull();
    expect(screen.queryByText("santé machines")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: /Ce qu'il sait/ }));
    expect(screen.getByText("explorer")).toBeVisible();
    expect(screen.getByText("santé decisions")).not.toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: /Sources et santé/ }));
    expect(screen.getByText("santé machines")).toBeVisible();
    expect(screen.getByText("explorer")).not.toBeVisible();
    expect(screen.getAllByRole("tabpanel")).toHaveLength(1);
  });

  it("les flèches du clavier passent d'un volet à l'autre", () => {
    rendre(<MemoirePage />);
    fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowLeft" });
    expect(screen.getByRole("tab", { selected: true }).textContent).toContain("Sources et santé");
  });

  it("la phrase de tête compte ce qui attend, et ne dit rien tant qu'une liste n'a pas répondu", async () => {
    rendre(<MemoirePage />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Lecture de la mémoire…");
    expect(await screen.findByText("1 souvenir attend ton avis")).toBeTruthy();
  });

  it("un rappel cliqué dans la surface remonte au ciel et y choisit son astre", () => {
    rendre(<MemoirePage />);
    fireEvent.click(screen.getByText("rappel m1"));
    expect(screen.getByTestId("galaxie").textContent).toContain("memory:long:m1");
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("un ancien lien vers un sous-onglet ouvre son volet et y descend", () => {
    expect(ALIAS_VUES.journal).toEqual(["neural", "journal"]);
    expect(ALIAS_VUES.sante_memoire).toEqual(["neural", "a-toi"]);
    vi.useFakeTimers();
    useCockpitStore.setState({ activeViewParam: "journal" });
    rendre(<MemoirePage />);
    const appels: Element[] = [];
    (Element.prototype.scrollIntoView as ReturnType<typeof vi.fn>).mockImplementation(function (this: Element) { appels.push(this); });
    vi.advanceTimersByTime(100);
    vi.useRealTimers();
    expect(appels.map((e) => e.id)).toContain("couche-journal");
    expect(screen.getByText("journal")).toBeVisible();
  });
});

describe("Constellations des volets", () => {
  it("tient chaque figure dans son cadre, avec des fils entre étoiles existantes", () => {
    for (const f of Object.values(FIGURES)) {
      const pts = projeter(f);
      for (const p of pts) { expect(p.x).toBeGreaterThanOrEqual(6.9); expect(p.x).toBeLessThanOrEqual(57.1); expect(p.y).toBeGreaterThanOrEqual(6.9); expect(p.y).toBeLessThanOrEqual(57.1); }
      for (const [a, b] of f.fils) { expect(pts[a]).toBeDefined(); expect(pts[b]).toBeDefined(); }
    }
  });

  it("dessine le ciel vu de la Terre : Bételgeuse en haut à gauche de Rigel", () => {
    const [betelgeuse, , , , , , rigel] = projeter(FIGURES.orion);
    expect(betelgeuse.x).toBeLessThan(rigel.x);
    expect(betelgeuse.y).toBeLessThan(rigel.y);
  });
});
