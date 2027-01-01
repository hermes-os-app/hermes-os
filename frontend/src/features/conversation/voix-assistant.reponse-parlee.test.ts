import { describe, expect, it } from "vitest";
import { modeDe } from "./voix-assistant";

// Incident du 2026-10-28 : en mode « Réponses vocales », la réponse à un message tapé ne se lisait pas
// (réglage `lire_tours_ecrits` sans interrupteur). La règle : tout mode sauf « silencieux » lit.
describe("mode vocal", () => {
  it("lit par défaut (réponses)", () => {
    expect(modeDe(null)).toBe("reponses");
  });
});
