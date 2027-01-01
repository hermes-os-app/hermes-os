import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useCockpitStore } from "@/hooks/use-store";
import { BilanSemaine } from "./bilan-semaine";

const vide = { du: 1, au: 2, faits: [], echecs: [], ecrans_non_ouverts: [], illisibles: [], proposition: null };
const jours = (...n: (number | null)[]) => n.map((c, i) => ({ jour: `2026-12-${22 + i}`, conversations: c, rendus: 0, travaux: 0 }));

// CONTRAT REMPLACÉ (2026-12-28) : la semaine était un repli en bas du Foyer, ouvert d'office du dimanche soir au lundi. Elle est
// maintenant une vue de la scène, à un bouton de la journée.
describe("Ta semaine", () => {
  it("montre les faits, une seule proposition et y mène", () => {
    render(<BilanSemaine b={{ ...vide, faits: ["3 rendus au Studio"], proposition: { texte: "Reprendre le plan 3", vue: "studio" }, illisibles: ["atelier"] }} />);
    expect(screen.getByText("3 rendus au Studio")).toBeInTheDocument();
    expect(screen.getByText(/1 source illisible : atelier/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Y aller" }));
    expect(useCockpitStore.getState().activeView).toBe("studio");
  });

  it("nomme le jour le plus chargé, sauf à égalité ou quand rien n'a pu se lire", () => {
    const { rerender } = render(<BilanSemaine b={{ ...vide, jours: jours(1, 36, 87, 21, 12, 15, 9) }} />);
    expect(screen.getByText("Jour le plus chargé : jeudi.")).toBeInTheDocument();
    rerender(<BilanSemaine b={{ ...vide, jours: jours(4, 4, 0) }} />);
    expect(screen.queryByText(/le plus chargé/)).toBeNull();
    rerender(<BilanSemaine b={{ ...vide, jours: jours(null, null) }} />);
    expect(screen.queryByText(/le plus chargé/)).toBeNull();
  });

  it("une semaine sans rien le dit, une semaine illisible aussi", () => {
    const { rerender } = render(<BilanSemaine b={vide} />);
    expect(screen.getByText("Rien de terminé cette semaine.")).toBeInTheDocument();
    rerender(<BilanSemaine b={undefined} erreur />);
    expect(screen.getByRole("alert")).toHaveTextContent(/ne se lit pas/);
  });
});
