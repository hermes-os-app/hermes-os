import { expect, it } from "vitest";
import { resumeNuit } from "./essai-de-nuit";

it("ne dit jamais réussi pour un essai pas joué", () => {
  const e = (etat: "ok" | "echec" | "passe") => ({ nom: etat, etat, dit: "" });
  expect(resumeNuit({ en_cours: false, le: 1, essais: [e("ok"), e("passe")] })).toBe("1 sur 2 réussis");
  expect(resumeNuit({ en_cours: false, le: 1, essais: [e("ok"), e("echec")] })).toBe("1 en échec");
  expect(resumeNuit({ en_cours: false, le: null, essais: [] })).toBe("premier passage cette nuit");
});
