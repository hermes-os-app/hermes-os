import { describe, expect, it } from "vitest";
import { idSouvenir } from "./fiche-edition";

/** Seuls les souvenirs épisodiques (`memory:long:<id>`) s'éditent : les notes de coffre et la
 *  mémoire de l'agent restent en lecture seule, Hermes n'y écrit pas. */
describe("idSouvenir", () => {
  it("extrait l'identifiant d'un souvenir épisodique", () => {
    expect(idSouvenir("memory:long:abc123")).toBe("abc123");
  });
  it("refuse la mémoire de l'agent et les notes de coffre", () => {
    expect(idSouvenir("memory:agent:USER.md")).toBeNull();
    expect(idSouvenir("note:Projets/x.md")).toBeNull();
  });
});
