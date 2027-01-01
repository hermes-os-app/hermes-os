import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { Canevas, CLE_DISPOSITION, type NoeudCanevas } from "./canevas";
import { surveillerLesNoms } from "./accessibilite.testing";

surveillerLesNoms();

// L'Atelier en canevas (2026-11-14). Incidents empêchés : des nœuds empilés les uns sur les autres au premier affichage
// (positions d'origine ignorant la hauteur réelle) ; une disposition écrite avant que l'opérateur n'ait touché à rien, qui
// figeait ensuite ce premier rangement provisoire.

class RO { observe() {} disconnect() {} unobserve() {} }

// jsdom n'expose pas `localStorage` ici (même contournement que mises-a-jour.test.tsx) : un stockage en mémoire.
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

const noeuds: NoeudCanevas[] = [
  { id: "decision", titre: "T'attend", couleur: "red", x: 0, y: 0, w: 400, contenu: <p>rien</p> },
  { id: "usine", titre: "L'usine", couleur: "orange", x: 500, y: 0, w: 600, contenu: <p>chantier</p> },
];

beforeEach(() => {
  window.localStorage.clear();
  vi.stubGlobal("ResizeObserver", RO);
  window.matchMedia = ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
});

describe("Canevas de l'Atelier", () => {
  it("rend chaque nœud avec sa tête, sa barre « Aller à » et sa minicarte", () => {
    render(<Canevas noeuds={noeuds} liens={[["decision", "usine", 1, "ton accord"]]} />);
    expect(screen.getByRole("region", { name: "T'attend" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "L'usine" })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "Aller à" }).textContent).toContain("L'usine");
    expect(screen.getByLabelText("Minicarte")).toBeTruthy();
  });

  it("ne sauvegarde rien tant que l'opérateur n'a pas agi, puis garde son premier geste", () => {
    render(<Canevas noeuds={noeuds} liens={[]} />);
    expect(window.localStorage.getItem(CLE_DISPOSITION)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Replier L'usine" }));
    const garde = JSON.parse(window.localStorage.getItem(CLE_DISPOSITION) ?? "{}");
    expect(garde.usine.replie).toBe(true);
    expect(screen.getByRole("button", { name: "Déplier L'usine" })).toBeTruthy();
  });

  it("relit la disposition gardée et ignore un nœud qui n'existe plus", () => {
    window.localStorage.setItem(CLE_DISPOSITION, JSON.stringify({ usine: { x: 1200, y: 40, w: 700, replie: false }, ancien: { x: 0, y: 0, w: 1, replie: false } }));
    render(<Canevas noeuds={noeuds} liens={[]} />);
    const usine = screen.getByRole("region", { name: "L'usine" });
    expect(usine.style.left).toBe("1200px");
    expect(usine.style.width).toBe("700px");
  });

  // Studio, 2026-12-11 : Tab vers un champ hors de vue poussait tout le canevas hors du cadre, sans retour possible.
  it("rend à la vue un défilement provoqué par le clavier, au lieu de rester décalé", () => {
    render(<Canevas noeuds={noeuds} liens={[]} />);
    const monde = screen.getByTestId("atelier-canevas"), plan = monde.firstElementChild as HTMLElement;
    const avant = plan.style.transform.match(/translate\((-?[\d.]+)px, ?(-?[\d.]+)px\)/)!;
    monde.scrollTop = 300;
    fireEvent.scroll(monde);
    const apres = plan.style.transform.match(/translate\((-?[\d.]+)px, ?(-?[\d.]+)px\)/)!;
    expect(monde.scrollTop).toBe(0);
    expect(Number(avant[2]) - Number(apres[2])).toBe(300);
  });

  // Audit du 2026-12-23 (B4) : le canevas s'ouvrait à 26 %, ses 1 650 éléments montés, un recentrage annulé par les mesures.
  const echelle = () => Number((screen.getByTestId("atelier-canevas").firstElementChild as HTMLElement).style.transform.match(/scale\(([\d.]+)\)/)![1]);
  const loin: NoeudCanevas[] = [
    ...noeuds,
    { id: "labo", titre: "Apprentissage", chiffre: { v: 7, l: "leçons" }, couleur: "blue", x: 6000, y: 0, w: 500, contenu: <label>Note<input /></label> },
  ];

  it("s'ouvre lisible (70 % au moins) sur le tableau demandé, sans monter ceux qui sont loin", () => {
    render(<Canevas noeuds={loin} liens={[]} colonnes={[["decision"], ["usine"], ["labo"]]} />);
    expect(echelle()).toBeGreaterThanOrEqual(0.7);
    expect(screen.getByText("chantier")).toBeTruthy();
  });

  it("un tableau hors de vue n'est pas monté ; y aller le monte", () => {
    window.localStorage.setItem(CLE_DISPOSITION, JSON.stringify({ labo: { x: 9000, y: 0, w: 500, replie: false } }));
    render(<Canevas noeuds={loin} liens={[]} />);
    expect(screen.queryByLabelText("Note")).toBeNull();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Aller à" })).getByRole("button", { name: /Apprentissage/ }));
    expect(screen.getByLabelText("Note")).toBeTruthy();
  });

  it("vu de loin, un tableau ne montre que son titre et son chiffre ; l'ouvrir le ramène à une taille lisible", () => {
    window.localStorage.setItem(CLE_DISPOSITION, JSON.stringify({ labo: { x: 9000, y: 0, w: 500, replie: false } }));
    render(<Canevas noeuds={loin} liens={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Tout voir" }));
    expect(echelle()).toBeLessThan(0.55);
    const fiche = screen.getByRole("button", { name: "Ouvrir Apprentissage" });
    expect(fiche.textContent).toContain("7");
    expect(screen.queryByLabelText("Note")).toBeNull();
    fireEvent.click(fiche);
    expect(echelle()).toBeGreaterThanOrEqual(0.7);
    expect(screen.getByLabelText("Note")).toBeTruthy();
  });

  it("la vue en liste montre un tableau à la fois et garde ce qui a été écrit dans un autre", () => {
    render(<Canevas noeuds={loin} liens={[]} focus="labo" />);
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "à relire" } });
    fireEvent.click(screen.getByRole("button", { name: "Liste" }));
    const aller = screen.getByRole("navigation", { name: "Aller à" });
    fireEvent.click(within(aller).getByRole("button", { name: /T'attend/ }));
    expect(screen.getAllByRole("region")).toHaveLength(1);
    expect(screen.getByRole("region", { name: "T'attend" })).toBeTruthy();
    fireEvent.click(within(aller).getByRole("button", { name: /Apprentissage/ }));
    expect((screen.getByLabelText("Note") as HTMLInputElement).value).toBe("à relire");
  });

  it("sous 900 px, la liste s'impose : pas de plan à glisser au doigt", () => {
    window.matchMedia = ((q: string) => ({ matches: q.includes("900px"), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    render(<Canevas noeuds={loin} liens={[]} />);
    expect(screen.getByTestId("atelier-canevas").dataset.mode).toBe("liste");
    expect(screen.queryByRole("button", { name: "Tout voir" })).toBeNull();
    expect(screen.getAllByRole("region")).toHaveLength(1);
  });

  it("un geste ailleurs dans la page amène au tableau, même deux fois de suite", () => {
    const { rerender } = render(<Canevas noeuds={loin} liens={[]} cible={null} />);
    rerender(<Canevas noeuds={loin} liens={[]} cible={{ id: "labo", n: 1 }} />);
    expect(screen.getByLabelText("Note")).toBeTruthy();
    const la = (screen.getByTestId("atelier-canevas").firstElementChild as HTMLElement).style.transform;
    fireEvent.click(within(screen.getByRole("navigation", { name: "Aller à" })).getByRole("button", { name: /T'attend/ }));
    expect((screen.getByTestId("atelier-canevas").firstElementChild as HTMLElement).style.transform).not.toBe(la);
    rerender(<Canevas noeuds={loin} liens={[]} cible={{ id: "labo", n: 2 }} />);
    expect((screen.getByTestId("atelier-canevas").firstElementChild as HTMLElement).style.transform).toBe(la);
  });
});
