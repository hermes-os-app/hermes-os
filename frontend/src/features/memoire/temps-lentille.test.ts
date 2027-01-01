import { describe, expect, it } from "vitest";
import type { KnowledgeNode } from "@/types/hermes";
import { agesAu, lentilleDe } from "./temps-lentille";

const n = (id: string, cree?: string): KnowledgeNode => ({ id, type: "MEMORY", label: id, metadata: cree ? { cree_le: cree } : {} });
const H = 3_600_000;

describe("remonter le temps", () => {
  it("un nœud créé après l'instant n'existe pas encore ; l'âge se compte depuis l'activité d'alors", () => {
    const t0 = Date.parse("2026-11-01T00:00:00Z");
    const noeuds = [n("ancien", "2026-10-01T00:00:00Z"), n("recent", "2026-11-10T00:00:00Z"), n("sans")];
    const act = new Map([["ancien", t0 - 5 * H], ["recent", t0 + 5 * H]]);
    const a = agesAu(noeuds, act, t0);
    expect(a.has("recent")).toBe(false);
    expect(a.get("ancien")).toBeCloseTo(5);
    expect(a.get("sans")).toBeNull(); // sans date : jamais présenté comme ancien
  });
});

describe("lentille de rappel", () => {
  const rep = { results: [
    { id: "r1", source: { magasin: "m", memory_id: "abc" }, score: 0.8, rang: 0 },
    { id: "r2", source: { magasin: "m", node_id: "note:x" }, score: null, rang: 3 },
    { id: "r3", source: { magasin: "m", node_id: "absent" }, score: 0.4, rang: 1 },
  ] } as never;
  it("ne garde que ce qui est dans la scène, score normalisé, rang en repli", () => {
    const m = lentilleDe(rep, new Set(["memory:long:abc", "note:x"]));
    expect(m.get("memory:long:abc")).toBe(1);
    expect(m.get("note:x")).toBeCloseTo(1 / 1.75);
    expect(m.has("absent")).toBe(false);
  });
});

import { diffAu } from "./temps-lentille";
describe("comparer deux dates", () => {
  it("sépare ce qui est apparu de ce qui s'est éteint", () => {
    const t1 = Date.parse("2026-11-01T00:00:00Z"), t2 = Date.parse("2026-11-20T00:00:00Z");
    const noeuds = [n("vieux", "2026-10-01T00:00:00Z"), n("neuf", "2026-11-10T00:00:00Z"), n("stable", "2026-10-01T00:00:00Z")];
    const act = new Map([["vieux", t1 - H], ["neuf", t2 - H], ["stable", t2 - H]]);
    const d = diffAu(noeuds, act, t2, t1); // l'ordre des deux dates n'importe pas
    expect(d.apparus).toEqual(["neuf"]);
    expect(d.eteints).toEqual(["vieux"]);
  });
});

import { retiensQue } from "./temps-lentille";
describe("retiens que", () => {
  it("extrait ce qu'il faut retenir, et ignore le reste", () => {
    expect(retiensQue("Retiens que le banc finit à 18h")).toBe("le banc finit à 18h");
    expect(retiensQue("retiens qu'il préfère le thé")).toBe("il préfère le thé");
    expect(retiensQue("retiens que ")).toBeNull();
    expect(retiensQue("que sais-tu de retiens que")).toBeNull();
  });
});

import { noteDeCoffre } from "./temps-lentille";
describe("note de coffre", () => {
  it("reconnaît obsidian:<coffre>:<chemin> et rien d'autre", () => {
    expect(noteDeCoffre("obsidian:v1:Projets/Hermes OS/Accueil.md")).toEqual({ coffre: "v1", chemin: "Projets/Hermes OS/Accueil.md" });
    expect(noteDeCoffre("memory:long:abc")).toBeNull();
  });
});
