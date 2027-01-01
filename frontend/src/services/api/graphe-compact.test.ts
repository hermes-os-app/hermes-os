import { expect, it } from "vitest";
import { deplier } from "./graphe-compact";

it("déplie la forme compacte, et laisse passer celle d'un serveur plus ancien", () => {
  expect(deplier({ forme: "compacte", types: ["MISSION", "TASK"], relations: ["contient"],
    nodes: [["m1", 0, "Site", "2026-12-01T10:00:00", null, { etat: "actif" }], ["t1", 1, "Page", null, null]], edges: [[0, 1, 0]] })).toEqual({
    nodes: [
      { id: "m1", type: "MISSION", label: "Site", cree_le: "2026-12-01T10:00:00", maj_le: null, metadata: { etat: "actif" } },
      { id: "t1", type: "TASK", label: "Page", cree_le: null, maj_le: null, metadata: {} },
    ],
    edges: [{ source: "m1", target: "t1", relation: "contient" }],
  });
  const ancien = { nodes: [], edges: [] };
  expect(deplier(ancien)).toBe(ancien);
});
