/** Conversation du 5 novembre : `three.txt` à la place de `trois.txt`, vu seulement sur le disque. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CarteLivraison, DireSansOutil, EchecTu, ReferencesRelues, EditionMessage, PlanDeLAgent, planInacheve } from "./preuve-du-tour";
import { CarteAccord, type AccordEntry } from "./accord-aegis";
import { conversationClient } from "@/services/client";

afterEach(() => vi.restoreAllMocks());

const livraison = (crees: string[]) => ({
  point: "abc", crees, modifies: [], supprimes: [], tronque: false, total: crees.length,
});

describe("DireSansOutil", () => {
  it("dit qu'une vérification annoncée n'a pas eu lieu", () => {
    render(<DireSansOutil phrase="Vérifié par terminal : date" />);
    expect(screen.getByTestId("dire-sans-outil").textContent).toContain("aucun outil");
  });
});

describe("EchecTu", () => {
  it("dit que la réussite annoncée suit une commande échouée", () => {
    render(<EchecTu phrase="tous les tests passent" panne="AssertionError" />);
    expect(screen.getByTestId("echec-tu").textContent).toBe("« tous les tests passent » : sa dernière commande a pourtant échoué (AssertionError).");
  });
});

describe("ReferencesRelues", () => {
  it("nomme les endroits cités qui n'existent pas", () => {
    render(<ReferencesRelues justes={2} fausses={["app.py:99"]} />);
    expect(screen.getByTestId("references-relues").textContent).toContain("à ne pas croire : app.py:99");
  });
});

describe("CarteLivraison", () => {
  it("dit déplacé, et non supprimé, un fichier rangé ailleurs à l'identique", () => {
    render(<CarteLivraison sessionId="c1" outilsEcriture livraison={{ point: "p", modifies: [], crees: ["2026-09/a.txt", "2026-10/b.txt"],
      supprimes: ["a.txt", "b.txt", "vieux.txt"], deplaces: [["a.txt", "2026-09/a.txt"], ["b.txt", "2026-10/b.txt"]] }} />);
    const dit = screen.getByTestId("livraison").textContent;
    expect(dit).toContain("2 fichiers déplacés");
    expect(dit).toContain("1 fichier supprimé");
    expect(dit).not.toContain("créé");
  });

  it("dit qu'une écriture annoncée n'a rien changé sur le disque", () => {
    render(<CarteLivraison sessionId="c1" livraison={livraison([])} outilsEcriture />);
    expect(screen.getByTestId("livraison-vide")).toBeTruthy();
  });

  it("n'affiche rien pour un tour sans écriture", () => {
    const { container } = render(<CarteLivraison sessionId="c1" livraison={livraison([])} outilsEcriture={false} />);
    expect(container.textContent).toBe("");
  });

  it("n'annule le tour qu'après confirmation", async () => {
    const revenir = vi.spyOn(conversationClient, "revenir").mockResolvedValue({} as never);
    render(<CarteLivraison sessionId="c1" livraison={livraison(["/p/three.txt"])} outilsEcriture />);
    expect(screen.getByText("three.txt")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Annuler ce tour" }));
    expect(revenir).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Oui" }));
    await waitFor(() => expect(revenir).toHaveBeenCalledWith("c1", "abc"));
    expect(await screen.findByText("Tour annulé sur le disque")).toBeTruthy();
  });

  it("montre la sortie d'une vérification en échec", async () => {
    vi.spyOn(conversationClient, "verifier").mockResolvedValue(
      { ran: true, passed: false, runner: "npm test", duree_s: 2, sortie: "1 failed" } as never);
    render(<CarteLivraison sessionId="c1" livraison={livraison(["/p/a.txt"])} outilsEcriture />);
    fireEvent.click(screen.getByRole("button", { name: "Vérifier" }));
    expect(await screen.findByText("npm test : en échec en 2 s")).toBeTruthy();
    expect(screen.getByText("1 failed")).toBeTruthy();
  });
});

describe("PlanDeLAgent", () => {
  const plan = (statut: string) => ({ etapes: [{ id: "1", texte: "créer", statut }] });

  it("ne propose de reprendre qu'un plan inachevé", () => {
    expect(planInacheve(plan("in_progress") as never)).toBe(true);
    expect(planInacheve(plan("completed") as never)).toBe(false);
    expect(planInacheve(null)).toBe(false);
  });

  it("relance le plan au clic", () => {
    const reprendre = vi.fn();
    render(<PlanDeLAgent plan={plan("pending") as never} onReprendre={reprendre} />);
    fireEvent.click(screen.getByRole("button", { name: "Reprendre le plan" }));
    expect(reprendre).toHaveBeenCalledOnce();
  });
});

describe("EditionMessage", () => {
  it("ne remet les fichiers que si c'est coché", () => {
    const valider = vi.fn();
    render(<EditionMessage texte="crée a" point="p1" onValider={valider} onAnnuler={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Message modifié"), { target: { value: "crée b" } });
    fireEvent.click(screen.getByRole("button", { name: "Relancer dans une branche" }));
    expect(valider).toHaveBeenLastCalledWith("crée b", undefined);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Relancer dans une branche" }));
    expect(valider).toHaveBeenLastCalledWith("crée b", "p1");
  });

  it("sans fichiers touchés, rien à cocher", () => {
    render(<EditionMessage texte="a" onValider={vi.fn()} onAnnuler={vi.fn()} />);
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("CarteAccord, portée de projet", () => {
  const accord = (portee_racine?: string) => ({
    approval_id: "a1", action: "ls", action_type: "system_command", raison: "r", risque: "élevé",
    expire_le: new Date(Date.now() + 60000).toISOString(), etat: "attente", portee_racine,
  }) as AccordEntry;

  it("une commande sensible n'a pas le bouton de projet", () => {
    render(<CarteAccord accord={accord()} onDecider={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Projet · 30 min" })).toBeNull();
  });

  it("l'accord de projet transmet la racine", () => {
    const decider = vi.fn();
    render(<CarteAccord accord={accord("/p")} onDecider={decider} />);
    fireEvent.click(screen.getByRole("button", { name: "Projet · 30 min" }));
    expect(decider).toHaveBeenCalledWith("a1", true, "/p");
  });
});
