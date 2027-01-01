import { afterEach, describe, expect, it } from "vitest";
import { toucheRail } from "./rail-touches";

const touche = (plus: Partial<Parameters<typeof toucheRail>[0]>) =>
  toucheRail({ key: "", code: "", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, target: document.body, ...plus });

describe("touches de la barre des lieux", () => {
  afterEach(() => { document.body.innerHTML = ""; });

  it("un clavier français ouvre le lieu sans majuscule (1 écrit « & »)", () => {
    expect(touche({ key: "&", code: "Digit1" })).toBe(1);
    expect(touche({ key: "7", code: "Numpad7" })).toBe(7);
    expect(touche({ key: "8", code: "Digit8" })).toBeNull();
  });

  it("ne vole ni la saisie d'un champ, ni un raccourci du navigateur", () => {
    const champ = document.createElement("textarea");
    expect(touche({ key: "b", target: champ })).toBeNull();
    expect(touche({ key: "1", code: "Digit1", ctrlKey: true })).toBeNull();
  });

  it("se tait sous une fenêtre ouverte", () => {
    document.body.innerHTML = '<div aria-modal="true"></div>';
    expect(touche({ key: "3", code: "Digit3" })).toBeNull();
  });

  it("virgule, b et barre oblique", () => {
    expect([",", "b", "/"].map((key) => touche({ key }))).toEqual(["reglages", "replier", "chercher"]);
  });
});
