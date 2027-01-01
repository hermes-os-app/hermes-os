import { describe, expect, it } from "vitest";
import { carteSansModele, nomsCourts, auCentre, AXES, cible, empreinte, phraseDesRoles, placer, type EssaimModele, type Grain } from "./nuee-logique";

const m = (tag: string, p: Partial<EssaimModele> = {}): EssaimModele => ({ tag, nom: tag, gio: 12, charge: false, processeur: false, actif: true, lecture: 400, ecriture: 40, notes: { code: 5 }, vieux: false, ...p });
const grain = (p: Partial<Grain> = {}): Grain => ({ a: 1, r: 0.9, p: 0.8, q: 0.4, s: 0.5, x: 0, y: 0, fx: 0, fy: 0, ...p });
const flotte = Array.from({ length: 17 }, (_, i) => m(`m${i}`, { gio: 2 + i * 0.75, charge: i === 4 }));

describe("la nuée des modèles", () => {
  it.each([360, 860])("aucun essaim ne sort de la scène, à %i px de large", (l) => {
    for (const vue of ["memoire", "forces"] as const) {
      const p = placer(vue, flotte, l, "m4");
      for (const q of p.places) { expect(q.x - q.r).toBeGreaterThan(0); expect(q.x + q.r).toBeLessThan(l); expect(q.y - q.r).toBeGreaterThan(0); expect(q.y + q.r).toBeLessThan(p.hauteur); }
    }
  });
  it("le plus gros modèle chargé est au centre ; rien de chargé, rien au centre", () => {
    expect(auCentre([m("petit", { charge: true, gio: 2 }), m("gros", { charge: true, gio: 14 })])).toBe("gros");
    expect(auCentre([m("a")])).toBeNull();
  });
  it("une carte pleine d'un modèle que Hermes ne suit plus ne se dit jamais libre (2026-12-28)", () => {
    expect([carteSansModele(14.5), carteSansModele(0.7), carteSansModele(null)]).toEqual(["occupee", "libre", "inconnue"]);
  });
  it("un nom court garde de quoi séparer deux jumeaux", () => {
    // Les noms entiers se recouvraient sous les essaims (2026-12-28).
    expect(nomsCourts(["Qwen 4 35 Md compact · 1 M", "Qwen 3.8 Flash Gyro · 131 k", "Qwen 3.8 Flash Gyro · 262 k", "LFM 3 1,7 Md agents"]))
      .toEqual(["Qwen 4", "Qwen 3.8 Gyro · 131 k", "Qwen 3.8 Gyro · 262 k", "LFM 3 agents"]);
  });
  it("une vitesse non mesurée ne dessine aucun courant", () => {
    const p = placer("vitesses", [m("a", { lecture: null }), m("b", { lecture: null, ecriture: null })], 860, null);
    expect(p.places[0].lecture).toBe(0);
    expect(p.places[1].cache).toBe(true);
    const [x] = cible("vitesses", m("a", { lecture: null }), grain({ q: 0.1 }), p.places[0], 0, p, { lecture: 1, ecriture: 40 });
    expect(x).toBeGreaterThanOrEqual(p.places[0].x1 as number);
  });
  it("une compétence non mesurée laisse un vide, et une seule note ne fait pas un cercle", () => {
    const haut = (i: number) => -Math.PI / 2 + (i * Math.PI * 2) / AXES.length;
    for (let i = 0; i < 40; i++) {
      const [x, y] = empreinte({ code: 8 }, grain({ q: i / 40, s: (i % 7) / 7, p: 0.5 + i / 80 }), 0, 0, 70, 0);
      const ecart = Math.abs(Math.atan2(y, x) - haut(1));
      expect(ecart).toBeLessThan(0.4);
    }
    expect(empreinte({}, grain(), 3, 4, 70, 0)).toEqual([3, 4]);
  });
  it("la phrase compte les conseils sans jamais en inventer", () => {
    const r = (etat: string) => ({ conseil: { etat } });
    const dire = (...e: string[]) => phraseDesRoles({ roles: e.map(r) } as never);
    expect(dire("mieux", "mieux", "a_mesurer")).toBe("2 rôles ont mieux, 1 attend une mesure.");
    expect(dire("a_mesurer")).toBe("1 rôle attend une mesure.");
    expect(dire("bien", "service")).toBe("Chaque rôle a son meilleur modèle.");
    expect(phraseDesRoles(undefined)).toBeNull();
  });
});
