import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { studioClient } from "@/services/api/studio";
import { Decortiqueur } from "./decortiqueur";

afterEach(() => vi.restoreAllMocks());

const rendre = (projet: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Decortiqueur projet={projet} /></QueryClientProvider>);

describe("décortiquer une vidéo depuis le Studio", () => {
  it("sans projet, rien ne part : l'analyse se range dans le dossier du projet", () => {
    rendre("");
    expect(screen.getByText(/Choisis d'abord un projet/)).toBeTruthy();
  });

  it("lance l'analyse de la vidéo choisie et montre chaque plan avec sa caméra mesurée", async () => {
    vi.spyOn(studioClient, "outputs").mockResolvedValue({ racine: "", fichiers: [
      { chemin: "Projets/Bleach/reference/ref.mp4", absolu: "", genre: "video", octets: 1, modifie: 0 }] });
    vi.spyOn(studioClient, "analyses").mockResolvedValue({ analyses: [{ nom: "ref", dossier: "Projets/Bleach/decortique/ref", phase: "fini",
      fiches: true, plans: [{ plan: 6, debut: 14.4, fin: 16.8, duree: 2.38, camera: "fixe", action: "modérée", flash: false,
        planche: "plan06.png", cadrage: "plan rapproché", deroule: "La créature bascule en arrière.", plus_haut: "creature" }] }] });
    const envoi = vi.spyOn(studioClient, "decortiquer").mockResolvedValue({ success: true, dossier: "Projets/Bleach/decortique/ref" });
    rendre("Bleach");
    await waitFor(() => expect(screen.getByText(/La créature bascule en arrière/)).toBeTruthy());
    expect(screen.getByText(/Le plus haut : creature/)).toBeTruthy();
    fireEvent.change(await screen.findByRole("combobox"), { target: { value: "Projets/Bleach/reference/ref.mp4" } });
    fireEvent.change(screen.getByPlaceholderText("0"), { target: { value: "4" } });
    fireEvent.change(screen.getByPlaceholderText("tout"), { target: { value: "42" } });
    fireEvent.click(screen.getByRole("button", { name: "Décortiquer" }));
    await waitFor(() => expect(envoi).toHaveBeenCalledWith({ projet: "Bleach", chemin: "Projets/Bleach/reference/ref.mp4", debut: 4, fin: 42, vision: true, personnages: "" }));
  });
});
