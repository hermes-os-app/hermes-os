import { describe, expect, it } from "vitest";
import { analyserEchantillons } from "./analyse-micro";

const bloc = (valeur: (i: number) => number, n = 4800) => Float32Array.from({ length: n }, (_, i) => valeur(i));

describe("analyserEchantillons", () => {
  it("une capture vide n'est jamais « correct »", () => {
    expect(analyserEchantillons([]).verdict).toBe("aucun_signal");
    expect(analyserEchantillons([]).rmsDb).toBeNull();
  });
  it("le silence est un silence", () => {
    expect(analyserEchantillons([bloc(() => 0)]).verdict).toBe("aucun_signal");
  });
  it("un signal faible est signalé trop faible", () => {
    expect(analyserEchantillons([bloc((i) => 0.003 * Math.sin(i / 5))]).verdict).toBe("trop_faible");
  });
  it("un signal écrêté est saturé même si son niveau moyen est bon", () => {
    const m = analyserEchantillons([bloc((i) => (Math.sin(i / 5) > 0 ? 1 : -1))]);
    expect(m.verdict).toBe("sature");
    expect(m.saturation).toBeGreaterThan(0.5);
  });
  it("un niveau de parole normal est correct, avec ses dBFS", () => {
    const m = analyserEchantillons([bloc((i) => 0.2 * Math.sin(i / 7))]);
    expect(m.verdict).toBe("correct");
    expect(m.rmsDb).toBeGreaterThan(-20);
    expect(m.creteDb).toBeCloseTo(-14, 0);
  });
});
