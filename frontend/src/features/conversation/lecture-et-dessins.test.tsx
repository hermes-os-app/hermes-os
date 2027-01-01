import { fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { describe, expect, it } from "vitest";
import { graduations, lireGraphique, lireSchema, ranger } from "./blocs-dessines";
import { CorpsDeReponse, separerFinal, Sommaire } from "./lecture-du-fil";
import { MarkdownMessage } from "./markdown-message";
import { direTravail } from "./suites";

describe("les dessins", () => {
  const g = '{"type":"barres","titre":"Vitesse","unite":"tok/s","x":["Tiel","Qwen4"],"series":[{"nom":"écriture","valeurs":[70,95]}]}';
  it("dessine un graphique écrit dans la réponse, malgré la coloration du code", () => {
    render(<MarkdownMessage content={"Voici :\n\n```graphique\n" + g + "\n```"} />);
    expect(screen.getByRole("img", { name: "Vitesse" }).querySelectorAll("rect")).toHaveLength(2);
  });
  it("garde un trou au lieu d'inventer un zéro", () => {
    expect(lireGraphique('{"x":["a","b"],"series":[{"nom":"s","valeurs":[1]}]}')?.series[0].valeurs).toEqual([1, null]);
    expect(lireGraphique('{"x":["a"],"series":[]}')).toBeNull();
  });
  it("montre le texte d'un dessin illisible", () => {
    render(<MarkdownMessage content={"```schema\n{pas du json\n```"} />);
    expect(screen.getByText(/Dessin illisible/)).toBeTruthy();
  });
  it("gradue en nombres ronds", () => {
    expect(graduations(0, 95)).toEqual([0, 25, 50, 75, 100]);
    expect(graduations(5, 5).length).toBeGreaterThan(1);
  });
  it("range un schéma de gauche à droite, boucle comprise", () => {
    const s = lireSchema('{"noeuds":[{"id":"a"},{"id":"b"},{"id":"c"}],"liens":[{"de":"a","vers":"b"},{"de":"b","vers":"c"},{"de":"c","vers":"a"},{"de":"a","vers":"fantome"}]}')!;
    expect(s.liens).toHaveLength(3);
    const p = ranger(s);
    expect([p.get("a")!.col, p.get("b")!.col, p.get("c")!.col]).toEqual([0, 1, 2]);
  });
});

describe("la réponse finale", () => {
  it("replie ce que l'agent disait en travaillant", () => {
    const recit = "Je regarde les fichiers.";
    render(<CorpsDeReponse contenu={`${recit}Il y en a trois.`} debutFinal={recit.length} />);
    expect(screen.getByText("Il y en a trois.").closest("details")).toBeNull();
    expect(screen.getByText(recit).closest("details")).not.toBeNull();
  });
  it("ne coupe jamais un bloc de code, ni une réponse sans conclusion", () => {
    expect(separerFinal("```js\nlet a\n```", 8).recit).toBe("");
    expect(separerFinal("tout est là", 11).final).toBe("tout est là");
  });
});

it("le sommaire n'apparaît que dans une longue conversation", () => {
  const m = (n: number) => Array.from({ length: n }, (_, i) => ({ id: String(i), role: "user", content: `question ${i}` }));
  const { rerender } = render(<Sommaire messages={m(4)} />);
  expect(screen.queryByText("question 0")).toBeNull();
  rerender(<Sommaire messages={m(5)} />);
  fireEvent.click(screen.getByText("question 0"));
});

it("un travail dit pourquoi il attend", () => {
  const t = { id: "s", genre: "fond", session_id: "c", texte: "x", statut: "en_attente", cree: 0, modifie: 0 } as const;
  expect(direTravail(t, true)).toContain("carte");
  expect(direTravail(t, false)).toContain("dès que");
});
