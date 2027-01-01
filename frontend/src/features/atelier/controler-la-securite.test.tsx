import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { TravailFactory } from "@/services/client";

const f = vi.hoisted(() => ({ ouvrirNouvelle: vi.fn() }));
vi.mock("@/components/palette-elements", () => ({ ouvrirNouvelle: f.ouvrirNouvelle }));

import { ActionsTravail } from "./travail";

const travail = (statut: string, projet_id = "p1") => ({ id: "t1", titre: "Minuteur", statut, projet_id, etapes: [], roles: [], changements: null }) as unknown as TravailFactory;
const poser = (t: TravailFactory) => render(<QueryClientProvider client={new QueryClient()}><ActionsTravail t={t} /></QueryClientProvider>);
beforeEach(() => { f.ouvrirNouvelle.mockReset().mockResolvedValue(undefined); });
afterEach(cleanup);

describe("Contrôler la sécurité depuis l'Atelier", () => {
  it("ouvre le chat sur le projet, la commande écrite et pas envoyée", () => {
    poser(travail("COMPLETED"));
    fireEvent.click(screen.getByRole("button", { name: "Contrôler la sécurité" }));
    expect(f.ouvrirNouvelle).toHaveBeenCalledWith({ projet: "p1", texte: "/securite" });
  });

  it("n'est pas proposé tant que le travail n'est pas fini, ni sans projet", () => {
    poser(travail("RUNNING"));
    poser(travail("COMPLETED", ""));
    expect(screen.queryByRole("button", { name: "Contrôler la sécurité" })).toBeNull();
  });

  it("dit que le chat n'a pas répondu", async () => {
    f.ouvrirNouvelle.mockRejectedValue(new Error("503"));
    poser(travail("COMPLETED"));
    fireEvent.click(screen.getByRole("button", { name: "Contrôler la sécurité" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
  });
});
