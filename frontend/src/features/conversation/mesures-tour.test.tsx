/** Les mesures d'un tour s'affichent avec leur nature — et rien ne
 *  s'invente quand rien n'est connu (incident du 2026-10-14 : des
 *  fragments de flux affichés comme des jetons, une jauge qui disparaissait
 *  au lieu de dire « inconnu »). */
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { InspecteurTour, JaugeContexte, seuilEffectif, statutUnifie, texteValeur } from "./mesures-tour";
import type { MetriquesFinales } from "@/services/conversation-stream";

const I = { valeur: null, nature: "indisponible" as const };

describe("texteValeur", () => {
  it("distingue mesuré, estimé et indisponible", () => {
    expect(texteValeur({ valeur: 1200, nature: "mesuree" })).toMatch(/^1\s?200$/);
    expect(texteValeur({ valeur: 12.34, nature: "estimee" }, "jet/s", 1)).toBe("≈12,3 jet/s");
    expect(texteValeur(I, "s")).toBe("—");
    expect(texteValeur(undefined)).toBe("—");
  });
});

describe("JaugeContexte", () => {
  it("reste visible avant le premier tour, sans chiffre inventé", () => {
    render(<JaugeContexte />);
    const j = screen.getByTestId("jauge-contexte");
    expect(j.dataset.niveau).toBe("inconnu");
    expect(j.textContent).toContain("—");
    expect(j.getAttribute("title")).toContain("Fenêtre inconnue");
  });

  it("passe en attention à 70 % et en critique à 85 %", () => {
    const { rerender } = render(<JaugeContexte courant={{ valeur: 6000, nature: "mesuree" }} fenetre={10000} />);
    expect(screen.getByTestId("jauge-contexte").dataset.niveau).toBe("normal");
    rerender(<JaugeContexte courant={{ valeur: 7000, nature: "mesuree" }} fenetre={10000} />);
    expect(screen.getByTestId("jauge-contexte").dataset.niveau).toBe("attention");
    rerender(<JaugeContexte courant={{ valeur: 8600, nature: "mesuree" }} fenetre={10000} />);
    expect(screen.getByTestId("jauge-contexte").dataset.niveau).toBe("critique");
  });

  it("dit « allégé » quand l'agent a retiré du contexte, et seulement sur deux mesures (essai réel, 2026-12-26)", () => {
    const m = (valeur: number, nature: "mesuree" | "estimee" = "mesuree") => ({ valeur, nature });
    const { rerender } = render(<JaugeContexte avant={m(48045)} courant={m(26300)} fenetre={131072} />);
    expect(screen.getByTestId("contexte-allege")).toBeTruthy();
    expect(screen.getByTestId("jauge-contexte").getAttribute("title")).toContain("48 k → 26 k jetons");
    rerender(<JaugeContexte avant={m(48045)} courant={m(47000)} fenetre={131072} />);
    expect(screen.queryByTestId("contexte-allege")).toBeNull();
    rerender(<JaugeContexte avant={m(48045)} courant={m(26300, "estimee")} fenetre={131072} />);
    expect(screen.queryByTestId("contexte-allege")).toBeNull();
  });

  it("marque une estimation comme telle", () => {
    render(<JaugeContexte courant={{ valeur: 500, nature: "estimee", source: "caractères / 4" }} fenetre={1000} />);
    expect(screen.getByTestId("jauge-contexte").textContent).toContain("≈50%");
  });
});

describe("statutUnifie", () => {
  it("lit les événements observés", () => {
    expect(statutUnifie({})).toBeNull();
    expect(statutUnifie({ statutTour: "en_cours", approbationEnAttente: true })?.libelle).toBe("attend ton accord");
    expect(statutUnifie({ statutTour: "en_cours", metriquesVives: { relecture: [20000, 80000] } as never })?.libelle)
      .toBe("relit le contexte · 25 % de 80 k jetons");
    expect(statutUnifie({ statutTour: "en_cours", metriquesVives: {
      debit_generation: I, contexte: I, fenetre: null, outils_en_cours: 1, appels_modele: 0 } })?.libelle).toBe("outil en cours");
    expect(statutUnifie({ statutTour: "interrompu" })?.ton).toBe("alerte");
    expect(statutUnifie({ statutTour: "termine", error: "x" })?.ton).toBe("erreur");
  });
});

describe("InspecteurTour", () => {
  const f: MetriquesFinales = {
    fenetre: 32768, entree: { valeur: 900, nature: "mesuree" }, sortie: { valeur: 120, nature: "mesuree" },
    ttft_s: { valeur: 1.2, nature: "mesuree" }, debit_generation: { valeur: 48.5, nature: "mesuree" },
    duree_tour_s: { valeur: 14, nature: "mesuree" }, debit_global: { valeur: 8.6, nature: "mesuree" },
    temps_outils_s: { valeur: 9, nature: "mesuree" }, contexte: { valeur: 1020, nature: "mesuree" },
    contexte_pic: { valeur: 1500, nature: "mesuree" }, appels_modele: 2, fragments_contenu: 40,
  };

  it("résume puis détaille, débit de génération et débit global séparés", () => {
    render(<InspecteurTour metriques={f} statut="termine" modele="m" runtime="direct" />);
    const bouton = screen.getByRole("button");
    expect(bouton.textContent).toContain("premier mot après 1,2 s");
    fireEvent.click(bouton);
    expect(screen.getByText("débit de génération")).toBeTruthy();
    expect(screen.getByText("débit global du tour")).toBeTruthy();
    expect(screen.getByText("pic de contexte")).toBeTruthy();
  });

  it("ne rend rien sans mesure", () => {
    const { container } = render(<InspecteurTour />);
    expect(container.textContent).toBe("");
  });
});

describe("compaction", () => {
  it("la jauge alerte au seuil réel de l'agent, pas à 85 %", () => {
    // 2026-10-08 : l'agent a compacté à 75 % (147 456 / 196 608).
    const seuil = { jetons: 147456, pourcentage: 0.75, source: "Hermes Agent" };
    render(<JaugeContexte courant={{ valeur: 150000, nature: "mesuree" }} fenetre={196608} seuil={seuil} />);
    expect(screen.getByTestId("jauge-contexte").getAttribute("data-niveau")).toBe("critique");
    expect(screen.getByTestId("repere-compaction")).toBeTruthy();
    expect(seuilEffectif(196608, null)).toEqual({ pct: 85, auto: false });
  });

  it("le statut dit que l'agent compacte, pas qu'il génère", () => {
    const vives = { debit_generation: { valeur: null, nature: "indisponible" as const },
      contexte: { valeur: null, nature: "indisponible" as const }, fenetre: null,
      outils_en_cours: 0, appels_modele: 1, compaction_en_cours_s: 42 };
    expect(statutUnifie({ statutTour: "en_cours", metriquesVives: vives })?.libelle).toBe("compacte le contexte");
  });
});
