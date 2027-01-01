import { describe, expect, it } from "vitest";
import { MODELES_ROUTINE } from "./modeles-routine";

describe("Modèles de routine", () => {
  it("la réponse de l'opérateur entre dans la consigne, et chacun se lance à une heure valable", () => {
    for (const m of MODELES_ROUTINE) {
      expect(m.consigne("les voiliers en bois"), m.id).toContain("les voiliers en bois");
      expect(m.heure, m.id).toMatch(/^([01]\d|2[0-3]):[0-5]\d$/);
    }
    expect(new Set(MODELES_ROUTINE.map((m) => m.id)).size).toBe(MODELES_ROUTINE.length);
  });
});
