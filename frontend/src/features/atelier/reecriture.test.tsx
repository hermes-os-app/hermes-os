import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

const reecrire = vi.fn();
vi.mock("@/services/client", async (vrai) => {
  const m = await vrai<typeof import("@/services/client")>();
  return { ...m, factoryClient: { ...m.factoryClient, reecrireLaDemande: (d: unknown) => reecrire(d) } };
});
import { ReecrireLaDemande } from "./reecriture";

afterEach(() => { cleanup(); reecrire.mockReset(); });

const PROPOSITION = {
  success: true, modele: "mistral-5-nano-compact-262k", titre: "Liste de courses", demande: "**But** : tenir une liste.", criteres: ["Un article ajouté apparaît"],
  suppositions: ["Une seule liste"], oublies: ["42"], nature: "Site statique", ampleur: "Parcours complet",
  questions: [{ question: "Où la liste est-elle gardée ?", reponses: ["Dans le navigateur", "Dans un fichier"] }],
};
const monter = (onUtiliser = vi.fn()) => {
  render(<QueryClientProvider client={new QueryClient()}><ReecrireLaDemande demande="une liste de 42 courses" titre="" projet="p1" onUtiliser={onUtiliser} /></QueryClientProvider>);
  fireEvent.click(screen.getByText("Préparer pour la Factory"));
  return onUtiliser;
};

describe("Préparer la demande pour la Factory", () => {
  it("montre ce qui a été ajouté et perdu, et ne remplace rien sans un clic", async () => {
    reecrire.mockResolvedValue(PROPOSITION);
    const onUtiliser = monter();
    expect(await screen.findByText("Une seule liste")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("42");
    expect(onUtiliser).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Utiliser"));
    expect(onUtiliser).toHaveBeenCalledWith({ titre: "Liste de courses", demande: "**But** : tenir une liste.", criteres: ["Un article ajouté apparaît"] });
    expect(screen.queryByText("Une seule liste")).toBeNull();
  });

  it("une réponse à une question repart avec la demande d'origine", async () => {
    reecrire.mockResolvedValue(PROPOSITION);
    monter();
    fireEvent.click(await screen.findByText("Dans un fichier"));
    fireEvent.click(screen.getByText("Réécrire avec mes réponses"));
    await waitFor(() => expect(reecrire).toHaveBeenCalledTimes(2));
    expect(reecrire.mock.calls[1][0]).toEqual({ demande: "une liste de 42 courses", titre: "", projet_id: "p1", reponses: "Où la liste est-elle gardée ? Dans un fichier" });
  });

  it("un refus se lit, et la demande reste", async () => {
    reecrire.mockResolvedValue({ success: false, error: "la carte est prise" });
    const onUtiliser = monter();
    expect(await screen.findByText("la carte est prise")).toBeTruthy();
    expect(onUtiliser).not.toHaveBeenCalled();
  });
});
