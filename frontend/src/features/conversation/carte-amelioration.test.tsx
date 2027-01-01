import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CarteAmelioration } from "./carte-amelioration";
import { ameliorationsClient, type AmeliorationDTO } from "@/services/api/ameliorations";

const a = (x: Partial<AmeliorationDTO> = {}): AmeliorationDTO => ({
  id: "am_1", titre: "Compter juste", etat: "chantier", etape: "", raison: "", fichiers: [{ chemin: "backend/a.py", etat: "modifié" }],
  patch: "+x = 2", patch_tronque: false, refus: [], ...x });
const montrer = (x?: Partial<AmeliorationDTO>) => {
  vi.spyOn(ameliorationsClient, "voir").mockResolvedValue(a(x));
  render(<QueryClientProvider client={new QueryClient()}><CarteAmelioration id="am_1" titre="…" /></QueryClientProvider>);
};
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("la carte d'une amélioration de Hermes OS", () => {
  it("n'installe qu'au second clic, après avoir dit ce qui va se passer", async () => {
    const installer = vi.spyOn(ameliorationsClient, "installer").mockResolvedValue({ id: "am_1", etat: "essai" });
    montrer();
    fireEvent.click(await screen.findByRole("button", { name: "Essayer et installer" }));
    expect(installer).not.toHaveBeenCalled();
    expect(screen.getByText(/revient seul en arrière/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Installer" }));
    await vi.waitFor(() => expect(installer).toHaveBeenCalledWith("am_1"));
  });

  it("dit pourquoi elle ne s'installe pas, sans offrir le bouton", async () => {
    montrer({ refus: ["supprime des tests : test_a.py"] });
    expect(await screen.findByText(/supprime des tests/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Essayer et installer" })).toBeNull();
  });
});
