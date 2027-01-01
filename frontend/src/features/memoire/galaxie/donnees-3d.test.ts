import { describe, expect, it } from "vitest";
import { donneesGalaxie, poidsAstres } from "./donnees-3d";
import type { Astre, Lien } from "./scene";

const astre = (id: string, o: Partial<Astre> = {}) => ({ id, bras: 1, ageH: 2, fantome: false, ...o }) as Astre;
const lien = (source: string, target: string) => ({ source, target }) as Lien;

describe("donneesGalaxie", () => {
  it("ignore un lien vers un souvenir absent, et un lien vers soi", () => {
    const { donnees } = donneesGalaxie([astre("a"), astre("b")], [lien("a", "b"), lien("a", "disparu"), lien("a", "a")]);
    expect([...donnees.liens]).toEqual([0, 1]);
    expect([...donnees.deg]).toEqual([1, 1]);
  });

  it("range un souvenir près d'une voisine de sa famille, même moins reliée", () => {
    const astres = [astre("x"), astre("meme"), astre("autre", { bras: 3 }), astre("y", { bras: 3 })];
    const { donnees } = donneesGalaxie(astres, [lien("x", "autre"), lien("x", "meme"), lien("autre", "y")]);
    expect(donnees.amas[0]).toBe(1);
  });

  it("un âge inconnu reste inconnu, un âge énorme ne le devient pas", () => {
    const { donnees } = donneesGalaxie([astre("a", { ageH: null }), astre("b", { ageH: 1e6 }), astre("c")], []);
    expect([...donnees.age]).toEqual([65535, 65534, 20]);
  });

  it("une mémoire vide ne casse rien", () => expect(donneesGalaxie([], []).donnees.n).toBe(0));
});

describe("poidsAstres", () => {
  const astres = [astre("a"), astre("b", { fantome: true }), astre("c")];
  const rien = { survol: null, fenetre: null };
  it("cache ce qui est filtré, même survolé", () => {
    expect([...poidsAstres(astres, new Set(["a"]), { ...rien, survol: "c" })]).toEqual([1, 0, 0]);
  });
  it("met en retrait un souvenir périmé et ce que la lentille ne retient pas", () => {
    const tous = new Set(["a", "b", "c"]);
    expect(poidsAstres(astres, tous, rien)[1]).toBeCloseTo(0.22);
    const l = poidsAstres(astres, tous, { ...rien, lentille: new Map([["c", 0.5]]) });
    expect(l[0]).toBeCloseTo(0.15); expect(l[2]).toBeCloseTo(1.5);
  });
});
