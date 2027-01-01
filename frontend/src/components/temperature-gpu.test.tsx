import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { TemperatureGpu } from "./instrument-bar";

/** La température du GPU a disparu de la barre du haut à la refonte Braise
 *  (2026-10-23) et l'opérateur l'a réclamée sur tous les onglets. Non mesurée
 *  ≠ froide : un zéro de prudence ne s'affiche jamais comme « 0 °C ». */
afterEach(cleanup);

describe("TemperatureGpu", () => {
  it("affiche le bord de la puce et donne la jonction au survol", () => {
    render(<TemperatureGpu bord={36.4} jonction={43} />);
    const el = screen.getByTestId("temperature-gpu");
    expect(el.textContent).toContain("36");
    expect(el.getAttribute("title")).toContain("43 °C à la jonction");
  });

  it("non mesurée : des tirets, jamais un chiffre", () => {
    render(<TemperatureGpu bord={null} jonction={null} />);
    const el = screen.getByTestId("temperature-gpu");
    expect(el.textContent).not.toMatch(/\d/);
    expect(el.getAttribute("title")).toContain("non mesurée");
  });

  it("passe en alarme à 90 °C", () => {
    render(<TemperatureGpu bord={91} jonction={null} />);
    expect(screen.getByTestId("temperature-gpu").querySelector("b")?.getAttribute("style")).toContain("var(--alarm)");
  });
});
