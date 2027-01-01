import { cleanup, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { activitesClient, type ActiviteDTO } from "@/services/client";
import { Activites } from "./activites";

const a = (o: Partial<ActiviteDTO>): ActiviteDTO => ({
  id: "atelier:1", cible: "1", source: "atelier", titre: "Un minuteur", etat: "fini", preuve: "verifie", detail: "les tests passent",
  debut: 1, fin: Date.now() / 1000 - 600, vue: "execution", onglet: "1", dossier: true, ...o });
const monter = (en_cours: ActiviteDTO[], finies: ActiviteDTO[], illisibles: string[] = []) => {
  vi.spyOn(activitesClient, "lire").mockResolvedValue({ en_cours, finies, illisibles });
  return render(<QueryClientProvider client={new QueryClient()}><Activites /></QueryClientProvider>);
};
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Activites", () => {
  it("montre ce qui tourne, et range ce qui est fini avec son mot de preuve", async () => {
    monter([a({ id: "studio:p", source: "studio", titre: "Le phare", etat: "en_cours", preuve: "", fin: null, dossier: false })], [a({})]);
    expect(within(await screen.findByRole("list", { name: "En cours" })).getByText("Le phare")).toBeInTheDocument();
    expect(screen.getByText("Vérifié")).toHaveAttribute("data-preuve", "verifie");
    expect(screen.getByText("Un minuteur").closest("details")).not.toHaveAttribute("open");
    expect(screen.getByRole("link", { name: "Télécharger les preuves : Un minuteur", hidden: true })).toHaveAttribute("href", "/api/v1/activites/atelier/1/dossier");
  });

  it("ouvre la liste quand un contrôle dit non, et dit ce qui n'a pas été lu", async () => {
    monter([], [a({ preuve: "contredit" })], ["Studio"]);
    expect((await screen.findByText("Le contrôle dit non")).closest("details")).toHaveAttribute("open");
    expect(screen.getByRole("alert")).toHaveTextContent("Non lu : Studio.");
  });
});
