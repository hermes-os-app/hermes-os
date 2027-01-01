import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ProgrammeFactory } from "@/services/client";

const programme = (o: Partial<ProgrammeFactory>): ProgrammeFactory => ({
  id: "prog_1", titre: "Carnet complet", demande: "Un gestionnaire de notes", projet_id: "p", workspace: "/w",
  statut: "propose", raison: "", jalons: [], cree_le: 0, modifie_le: 0, fini_le: null, ...o,
});
let servi: ProgrammeFactory[] = [];
const proposer = vi.fn();
const valider = vi.fn();
const reprendre = vi.fn();
vi.mock("@/hooks/use-factory", () => ({
  useFluxFactory: () => "closed",
  useProgrammesFactory: () => ({ data: servi, isLoading: false, isError: false }),
  useCreerProgramme: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
  useProposerJalons: () => ({ mutate: proposer, isPending: false, isError: false }),
  useValiderProgramme: () => ({ mutate: valider, isPending: false, isError: false }),
  useReprendreProgramme: () => ({ mutate: reprendre, isPending: false, isError: false }),
  useAnnulerProgramme: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
}));
vi.mock("@/hooks/use-api", () => ({ useProjects: () => ({ data: [{ id: "p", name: "Carnet" }] }) }));
vi.mock("@/hooks/use-store", () => ({ useCockpitStore: (f: (s: unknown) => unknown) => f({ setActiveView: vi.fn() }) }));

import { avancement, ProgrammesView } from "./programmes-view";
import { surveillerLesNoms } from "./accessibilite.testing";

surveillerLesNoms();

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Atelier › Programmes", () => {
  it("compte les jalons terminés, sans rien estimer", () => {
    const j = (n: number, statut: "termine" | "a_faire") => ({ n, titre: `j${n}`, demande: "", criteres: [], travail_id: "", statut });
    expect(avancement({ jalons: [j(1, "termine"), j(2, "termine"), j(3, "a_faire")] })).toBe("2/3");
  });

  it("un programme sans jalon propose de les faire proposer, pas de les valider", () => {
    servi = [programme({})];
    render(<ProgrammesView />);
    fireEvent.click(screen.getByRole("button", { name: /Carnet complet/ }));
    fireEvent.click(screen.getByText("Proposer les étapes"));
    expect(proposer).toHaveBeenCalledWith("prog_1");
    expect(screen.queryByText("Valider et démarrer")).toBeNull();
  });

  it("rien ne démarre sans validation, et un programme bloqué se reprend", () => {
    const jalon = { n: 1, titre: "Auth", demande: "", criteres: ["login"], travail_id: "", statut: "a_faire" as const };
    servi = [programme({ jalons: [jalon] })];
    render(<ProgrammesView />);
    fireEvent.click(screen.getByRole("button", { name: /Carnet complet/ }));
    expect(valider).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Valider et démarrer"));
    expect(valider).toHaveBeenCalledWith("prog_1");
    cleanup();
    servi = [programme({ statut: "bloque", raison: "jalon échoué", jalons: [{ ...jalon, statut: "echoue" }] })];
    render(<ProgrammesView />);
    fireEvent.click(screen.getByRole("button", { name: /Carnet complet/ }));
    expect(screen.getByText("jalon échoué")).toBeTruthy();
    fireEvent.click(screen.getByText("Reprendre"));
    expect(reprendre).toHaveBeenCalledWith("prog_1");
  });
});
