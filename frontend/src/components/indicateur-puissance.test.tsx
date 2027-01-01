import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { JaugePuissance } from "./instrument-bar";
import type { PuissanceDTO } from "@/services/client";

/** Le défaut qu'il faut empêcher : afficher la puissance de la puce
 *  graphique comme « la consommation du PC ». Aucun wattmètre à la prise
 *  sur la machine cible (relevé du 2026-10-16). */

const base = (o: Partial<PuissanceDTO>): PuissanceDTO => ({
  composants: [], mesure_partielle_w: null, perimetre: "aucun", total_pc_mesure: false,
  avertissement: "ce n'est pas la consommation totale du PC", horodatage: 0, ...o,
});

afterEach(cleanup);

describe("JaugePuissance", () => {
  it("une mesure GPU s'affiche avec son périmètre et « partiel »", () => {
    render(<JaugePuissance erreur={false} watts={212.4} pic={226} donnees={base({
      mesure_partielle_w: 212.4, perimetre: "GPU",
      composants: [
        { composant: "gpu", statut: "mesure", watts: 212.4, portee: "puce graphique (PPT)" },
        { composant: "cpu", statut: "indisponible", raison: "compteur RAPL lisible par root seulement" },
      ],
    })} />);
    const el = screen.getByTestId("indicateur-puissance");
    expect(el.textContent).toContain("212 W");
    expect(el.textContent).toContain("GPU mesuré");
    expect(el.textContent).toContain("partiel");
    expect(el.getAttribute("title")).toContain("CPU : non mesuré — compteur RAPL lisible par root seulement");
    expect(el.getAttribute("title")).toContain("pas la consommation totale du PC");
  });

  it("aucun capteur : « non mesurée », jamais un chiffre", () => {
    render(<JaugePuissance erreur={false} watts={null} pic={null} donnees={base({})} />);
    const el = screen.getByTestId("indicateur-puissance");
    expect(el.textContent).toContain("non mesurée");
    // La légende de l'échelle (0…250 W) reste ; la valeur, elle, n'a pas de chiffre.
    expect(el.querySelector(".tete")?.textContent).not.toMatch(/\d+ W/);
  });

  it("backend injoignable : « illisible », dit comme tel", () => {
    render(<JaugePuissance erreur watts={null} pic={null} donnees={undefined} />);
    expect(screen.getByTestId("indicateur-puissance").textContent).toContain("illisible");
  });

  it("CPU en attente de sa seconde lecture : dit, hors de la somme", () => {
    render(<JaugePuissance erreur={false} watts={40} pic={40} donnees={base({
      mesure_partielle_w: 40, perimetre: "GPU",
      composants: [
        { composant: "gpu", statut: "mesure", watts: 40 },
        { composant: "cpu", statut: "en_attente", raison: "prochaine lecture" },
      ],
    })} />);
    expect(screen.getByTestId("indicateur-puissance").getAttribute("title")).toContain("CPU : en attente");
  });
});
