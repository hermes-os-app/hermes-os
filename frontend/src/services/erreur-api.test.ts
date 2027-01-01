import { afterEach, describe, expect, it, vi } from "vitest";
import { messageDe } from "@/features/arsenal/choisir-role";
import { fetchJSON } from "./api/base";
import { ErreurApi, erreurApi, statutDe } from "./erreur-api";

const reponse = (statut: number, texte: string, corps: string) => vi.stubGlobal("fetch", vi.fn(async () => new Response(corps, { status: statut, statusText: texte })));
afterEach(() => vi.unstubAllGlobals());

describe("le refus du serveur se lit tel quel", () => {
  it("l'Atelier affichait « 400 Bad Request: {\"detail\":… » sur un PC sans modèle principal (2027-01-01)", async () => {
    const phrase = "L'Atelier demande le modèle principal, qui n'est pas installé.";
    reponse(400, "Bad Request", JSON.stringify({ detail: phrase }));
    const e = await fetchJSON("/factory/travaux").catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ErreurApi);
    expect((e as Error).message).toBe(phrase);
    expect(statutDe(e)).toBe(400);
  });

  it("sans phrase, le code reste : « Not Found » seul n'apprend rien", () => {
    expect(erreurApi(404, "Not Found", '{"detail":"Not Found"}').message).toBe("404 Not Found");
    expect(erreurApi(502, "Bad Gateway", "<html>").message).toBe("502 Bad Gateway: <html>");
    expect(erreurApi(422, "Unprocessable Entity", '{"detail":[{"msg":"x"}]}').message).toContain('"msg":"x"');
  });

  it("une phrase qui commence par un nombre garde son début : les écrans retiraient « 409 Conflict: »", () => {
    const phrase = "3 modèles manquent : Mistral, Muse, Bonsai";
    expect(messageDe(erreurApi(409, "Conflict", JSON.stringify({ detail: phrase })))).toBe(phrase);
  });

  it("le code se lit aussi dans un ancien message, et une coupure du réseau n'en a pas", () => {
    expect(statutDe(new Error("409 Conflict: busy"))).toBe(409);
    expect(statutDe(new TypeError("Failed to fetch"))).toBeNull();
  });
});
