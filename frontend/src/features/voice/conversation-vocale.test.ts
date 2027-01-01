import { describe, expect, it } from "vitest";
import { extrairePhrases, textePrononcable } from "./conversation-vocale";

/* Voice 2.0 : la réponse est lue pendant qu'elle s'écrit. Ce qui se dit
   dépend entièrement de ces deux fonctions. */

describe("textePrononcable", () => {
  it("tait les blocs de code — épeler une fonction n'apprend rien", () => {
    expect(textePrononcable("Voici :\n```py\nprint(1)\n```\nFini.")).toBe("Voici : Fini.");
  });

  it("garde le texte des liens, pas leur adresse", () => {
    expect(textePrononcable("Voir [la doc](https://x.io/a) ou https://y.io.")).toBe("Voir la doc ou.");
  });

  it("retire la mise en forme Markdown", () => {
    expect(textePrononcable("## Titre\n- **gras** et `code`")).toBe("Titre gras et code");
  });
});

describe("extrairePhrases", () => {
  it("rend les phrases finies et garde la fin en attente", () => {
    const { phrases, reste } = extrairePhrases("La mission est lancée sur le dépôt. Trois sections");
    expect(phrases).toEqual(["La mission est lancée sur le dépôt."]);
    expect(reste).toBe("Trois sections");
  });

  it("n'envoie pas « Oui. » seul : une voix hachée sonne plus mal qu'un léger retard", () => {
    const { phrases } = extrairePhrases("Oui. C'est fait, les trois fichiers sont écrits. ");
    expect(phrases).toEqual(["Oui. C'est fait, les trois fichiers sont écrits."]);
  });

  it("n'attend pas une ponctuation qui n'arrivera jamais dans un bloc de code ouvert", () => {
    const { phrases, reste } = extrairePhrases("Le correctif est prêt, le voici. ```ts\nconst a = 1. ");
    expect(phrases).toEqual(["Le correctif est prêt, le voici."]);
    expect(reste.startsWith("```ts")).toBe(true);
  });

  it("jeton par jeton, rien ne se perd ni ne se répète", () => {
    const texte = "Première phrase assez longue pour partir. Deuxième phrase, elle aussi complète. Fin";
    let tampon = "";
    const dites: string[] = [];
    for (const c of texte) {
      tampon += c;
      const { phrases, reste } = extrairePhrases(tampon);
      dites.push(...phrases);
      tampon = reste;
    }
    expect(dites).toEqual([
      "Première phrase assez longue pour partir.",
      "Deuxième phrase, elle aussi complète.",
    ]);
    expect(tampon).toBe("Fin");
  });
});
