import { describe, expect, it } from "vitest";
import { cartesDe } from "./cartes-vivantes";

const appel = (result: string, name = "mcp__hermes_ollama__cockpit_do") => ({ name, arguments: {}, result });

describe("les cartes vivantes d'un tour", () => {
  const carte = { genre: "travail", id: "fact_1", titre: "Tri", page: "factory" };

  it("lit la carte, même réemballée dans une chaîne ou coupée", () => {
    const brut = JSON.stringify({ action: "factory.creer", fait: true, carte, resultat: { gros: "x".repeat(50) } });
    expect(cartesDe([appel(brut)])).toEqual([carte]);
    expect(cartesDe([appel(JSON.stringify({ result: brut }))])).toEqual([carte]);
    expect(cartesDe([appel(brut.slice(0, -30))])).toEqual([carte]);
  });

  it("montre le fichier qu'une application a rendu", () => {
    const rendu = { genre: "application", id: "2026-12-24_blender_a1", titre: "Sphère", page: "", fichier: "sphere.png" };
    expect(cartesDe([appel(JSON.stringify({ carte: rendu }))])).toEqual([rendu]);
  });

  it("une seule carte par objet, et rien d'un autre outil ni d'un genre inconnu", () => {
    const brut = JSON.stringify({ carte });
    expect(cartesDe([appel(brut), appel(brut)])).toHaveLength(1);
    expect(cartesDe([appel(brut, "read_file")])).toEqual([]);
    expect(cartesDe([appel(JSON.stringify({ carte: { ...carte, genre: "autre" } }))])).toEqual([]);
  });
});
