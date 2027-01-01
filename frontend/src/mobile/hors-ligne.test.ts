import { beforeEach, describe, expect, it, vi } from "vitest";
import { enAttente, estUneCoupure, garder, vider } from "../../../mobile/js/hors-ligne.js";

const w = window as unknown as { HermesAndroid?: unknown };

describe("ce qui se note PC éteint", () => {
  beforeEach(() => {
    const m = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) });
    delete w.HermesAndroid;
  });

  it("part au retour, avec ce que la coquille a gardé, et ne se retire qu'une fois reçu", async () => {
    garder("rappelle-moi le linge");
    const recu = vi.fn();
    w.HermesAndroid = { enAttente: () => '[{"id":"n1","texte":"du pain","le":5}]', recu };
    expect(enAttente().map((p) => p.texte)).toEqual(["rappelle-moi le linge", "du pain"]);
    await vider({ json: () => Promise.reject(new TypeError("coupé")) });
    expect(enAttente()).toHaveLength(2);
    const json = vi.fn(async (_c: string, i: { json: { entrees: { id: string; texte: string }[] } }) => ({ faits: i.json.entrees.map((e) => ({ ...e, dit: "ok" })) }));
    expect(await vider({ json })).toHaveLength(2);
    expect(localStorage.getItem("hermes.mobile.hors-ligne")).toBe("[]");
    expect(JSON.parse(recu.mock.calls[0][0])).toContain("n1");
  });

  it("ne garde que les coupures, pas les refus", () => {
    expect(estUneCoupure(new TypeError("Failed to fetch"))).toBe(true);
    expect(estUneCoupure(new Error("refusé"))).toBe(false);
  });
});
