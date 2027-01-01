import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useCockpitStore } from "@/hooks/use-store";
import type { LigneAttenteDTO } from "@/services/api/attente";

const f = vi.hoisted(() => ({ oui: vi.fn(), non: vi.fn() }));
vi.mock("@/hooks/use-api", () => ({
  useApproveAction: () => ({ mutate: f.oui, isPending: false, error: null }),
  useRejectAction: () => ({ mutate: f.non, isPending: false, error: null }),
}));

import { AToi } from "./a-toi";

const l = (o: Partial<LigneAttenteDTO>): LigneAttenteDTO => ({
  id: "x", cible: "x", source: "atelier", urgence: "bientot", titre: "Site vitrine", detail: "Le travail est arrêté.", depuis: null,
  vue: "execution", onglet: "t1", decision: false, ...o,
});
const liste = (lignes: LigneAttenteDTO[], illisibles: string[] = []) => ({ lignes, illisibles, partiel: false, compte: lignes.length });

beforeEach(() => { f.oui.mockReset(); f.non.mockReset(); });

describe("Foyer — ce qui t'attend", () => {
  it("une demande d'Aegis se tranche sur place, pour elle seule", () => {
    render(<AToi erreur={false} liste={liste([l({ id: "aegis:a1", cible: "a1", source: "aegis", urgence: "maintenant", titre: "Écrire notes.txt", decision: true })])} />);
    fireEvent.click(screen.getByRole("button", { name: "Autoriser une fois" }));
    expect(f.oui).toHaveBeenCalledWith({ id: "a1" });
    fireEvent.click(screen.getByRole("button", { name: "Refuser" }));
    expect(f.non).toHaveBeenCalledWith({ id: "a1" });
  });

  it("le reste s'ouvre au bon écran et n'offre aucun accord", () => {
    render(<AToi erreur={false} liste={liste([l({})])} />);
    expect(screen.queryByRole("button", { name: "Autoriser une fois" })).toBeNull();
    // Trois boutons « Ouvrir » de suite ne se distinguaient pas à la voix : chacun nomme son sujet.
    fireEvent.click(screen.getByRole("button", { name: /^Ouvrir : / }));
    expect(useCockpitStore.getState().activeView).toBe("execution");
  });

  it("ce qui n'est pas pressé se replie, et une source illisible se dit au lieu de compter zéro", () => {
    render(<AToi erreur={false} liste={liste([l({ id: "m", source: "memoire", urgence: "plus_tard", titre: "12 souvenirs à relire" })], ["Arsenal"])} />);
    expect(screen.getByText("Rien de pressé.")).toBeInTheDocument();
    expect(within(screen.getByRole("group")).getByText("12 souvenirs à relire")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Arsenal");
  });
});
