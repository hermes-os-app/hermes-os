import { describe, expect, it } from "vitest";
import { reconnaitre, reconnaitreSlash } from "./commandes-controle";

describe("plan de contrôle vocal", () => {
  it("reconnaît les commandes, à la politesse et à l'appel près", () => {
    expect(reconnaitre("Stop.")).toEqual({ genre: "stop" });
    expect(reconnaitre("Hermes, tais-toi")).toEqual({ genre: "silence" });
    expect(reconnaitre("Répète, s'il te plaît")).toEqual({ genre: "repete" });
    expect(reconnaitre("J'autorise.")).toEqual({ genre: "autorise" });
    expect(reconnaitre("Je refuse")).toEqual({ genre: "refuse" });
    expect(reconnaitre("parle plus lentement")).toEqual({ genre: "debit", sens: "plus_lent" });
    expect(reconnaitre("Mode silencieux")).toEqual({ genre: "mode", mode: "silencieux" });
  });

  it("un acquiescement n'est pas une autorisation", () => {
    // L'incident à empêcher : un « oui » dit à la volée approuvant la
    // dernière action venue.
    for (const enonce of ["oui", "d'accord", "vas-y", "ok", "oui oui", "c'est bon"]) {
      expect(reconnaitre(enonce)).toBeNull();
    }
  });

  it("une phrase qui contient une commande reste une phrase", () => {
    expect(reconnaitre("Comment est-ce que j'arrête le serveur ?")).toBeNull();
    expect(reconnaitre("autorise l'écriture de config.yaml puis relance")).toBeNull();
    expect(reconnaitre("stop les conteneurs docker")).toBeNull();
  });

  it("au clavier, seule la forme slash est une commande", () => {
    expect(reconnaitreSlash("/stop")).toEqual({ genre: "stop" });
    expect(reconnaitreSlash(" /Autorise ")).toEqual({ genre: "autorise" });
    expect(reconnaitreSlash("stop")).toBeNull();
    expect(reconnaitreSlash("/inconnue")).toBeNull();
  });
});
