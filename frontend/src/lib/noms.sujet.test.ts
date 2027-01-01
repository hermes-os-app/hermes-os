import { describe, expect, it } from "vitest";
import { nomModele, sujetDe } from "./noms";

describe("sujetDe", () => {
  it("donne le sujet, pas la consigne ni le chemin", () => {
    expect(sujetDe("Confie à un sous-agent (delegate_task) cette recherche : dans /home/x/Projects/hermes, trouve le port de LFM3"))
      .toBe("Trouve le port de LFM3");
    expect(sujetDe("/grill-me je veux un site")).toBe("Je veux un site");
    expect(sujetDe("[Contexte : la fin de la conversation précédente] reprends le plan")).toBe("Reprends le plan");
    expect(sujetDe("Lis ~/Documents/coffre/Accueil.md et résume")).toBe("Lis Accueil.md et résume");
  });
  it("laisse intacte une demande ordinaire, avec ses barres et ses heures", () => {
    expect(sujetDe("Compare 24/12 et 25/12, à 18:30")).toBe("Compare 24/12 et 25/12, à 18:30");
    expect(sujetDe("")).toBe("");
  });
  it("nomme les modèles que la barre affiche", () => {
    expect(nomModele("muse-glimmer-1.5-30b-262k")).toBe("Muse Glimmer 1.5 30 Md · 262 k");
    expect(nomModele("comfyui")).toBe("ComfyUI");
  });
});
