import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { questionLue } from "@/features/atelier/pilotage";
import { MarkdownMessage } from "./markdown-message";
import { CarteQuestion, ChoisirDansLeFil, lireChoix, QuestionAChoix } from "./question-a-choix";

afterEach(cleanup);

describe("Une question à choix", () => {
  it("part d'un clic, la recommandation est dite", () => {
    const repondre = vi.fn();
    render(<QuestionAChoix question="Quel format ?" choix={["PDF", "Word"]} recommande="PDF" onRepondre={repondre} />);
    expect(screen.getByText("conseillé")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Word" }));
    expect(repondre).toHaveBeenCalledWith("Word");
  });

  it("« Autre » envoie les mots de l'opérateur", () => {
    const repondre = vi.fn();
    render(<QuestionAChoix question="Quel format ?" choix={["PDF", "Word"]} onRepondre={repondre} />);
    fireEvent.click(screen.getByText("Autre…"));
    fireEvent.change(screen.getByLabelText("Ta réponse"), { target: { value: "les deux" } });
    fireEvent.click(screen.getByText("Répondre"));
    expect(repondre).toHaveBeenCalledWith("les deux");
  });

  it("plusieurs choix se valident ensemble, avec une remarque", () => {
    const repondre = vi.fn();
    render(<QuestionAChoix question="Lesquels ?" choix={["a", "b", "c"]} multiple onRepondre={repondre} />);
    fireEvent.click(screen.getByRole("button", { name: "a" }));
    fireEvent.click(screen.getByRole("button", { name: "c" }));
    expect(repondre).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Autre…"));
    fireEvent.change(screen.getByLabelText("Ta réponse"), { target: { value: "et d" } });
    fireEvent.click(screen.getByText("Répondre"));
    expect(repondre).toHaveBeenCalledWith(["a", "c", "et d"]);
  });

  it("un choix avec aperçu se regarde avant de se prendre, et seul son titre part", () => {
    const repondre = vi.fn();
    render(<QuestionAChoix question="Quelle page ?" choix={["Deux colonnes\nLe menu à gauche", "Une colonne\nLe menu en haut"]} recommande={"Deux colonnes\nLe menu à gauche"} onRepondre={repondre} />);
    expect(screen.getByText("Le menu à gauche")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Une colonne" }));
    expect(repondre).not.toHaveBeenCalled();
    expect(screen.getByText("Le menu en haut")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Choisir/ }));
    expect(repondre).toHaveBeenCalledWith("Une colonne");
  });

  it("se passe, et reste relisible une fois répondue", () => {
    const repondre = vi.fn();
    const q = { id: "q_1", question: "Quel format ?", choix: ["PDF", "Word"] };
    const { rerender } = render(<CarteQuestion q={{ ...q, etat: "attente" }} onRepondre={repondre} />);
    fireEvent.click(screen.getByText("Passer"));
    expect(repondre).toHaveBeenCalledWith("q_1", null);
    rerender(<CarteQuestion q={{ ...q, etat: "repondue", reponse: "PDF" }} onRepondre={repondre} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("PDF")).toBeTruthy();
  });
});

describe("Un bloc `choix` dans une réponse", () => {
  it("ce qui est en retrait sous une option est son aperçu, liste comprise", () => {
    expect(lireChoix("Laquelle ?\n- A\n  - un\n  - deux\n- B")).toEqual({ question: "Laquelle ?", choix: ["A\n- un\n- deux", "B"] });
  });

  const texte = "Voilà.\n\n```choix\nOn continue ?\n- Oui\n- Non\n- Autre\n```\n";

  it("devient des boutons dans le dernier message, et « Autre » n'est pas doublé", () => {
    const envoyer = vi.fn();
    render(<ChoisirDansLeFil.Provider value={envoyer}><MarkdownMessage content={texte} /></ChoisirDansLeFil.Provider>);
    expect(screen.queryByRole("button", { name: "Autre" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Non" }));
    expect(envoyer).toHaveBeenCalledWith("Non");
  });

  it("dans un ancien message, il se lit sans se cliquer", () => {
    render(<MarkdownMessage content={texte} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Oui · Non")).toBeTruthy();
  });

  it("à moitié écrit, il ne propose rien", () => expect(lireChoix("On continue ?\n- Oui")).toBeNull());
});

it("une question de l'Atelier porte ses réponses, ou s'affiche seule", () => {
  expect(questionLue("Quelle couleur ? (choix : bleu nuit / vert)")).toEqual({ question: "Quelle couleur ?", choix: ["bleu nuit", "vert"] });
  expect(questionLue("Quelle couleur ?").choix).toEqual([]);
});
