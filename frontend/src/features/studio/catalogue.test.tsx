import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogueStudioClient, RefusDuCatalogue, type VueDTO } from "@/services/api/studio-catalogue";
import { CatalogueStudio, familleDe, taille } from "./catalogue";

const VUE: VueDTO = {
  installe: true, recus: [{ rel: "loras/catalogue/krea2/encre.safetensors", famille: "krea2", genre: "lora", octets: 2e8, le: 1 }], arrivees: [],
  familles: [
    { id: "krea2", nom: "Krea 2", sert: "les images", licence: { nom: "Krea", lien: "https://exemple.test/l" }, condition: "Gratuite sous 1 million.", pret: true, manque_octets: 0, manque: [] },
    { id: "ltx", nom: "LTX 2.5", sert: "les vidéos", licence: { nom: "LTX", lien: "https://exemple.test/x" }, condition: "Europe comprise.", pret: false, manque_octets: 30.8e9, manque: ["a", "b"] },
  ],
};
const TROUVE = { source: "civitai" as const, id: "12", nom: "Encre de Chine", auteur: "quelqu-un", telechargements: 4200, ferme: false, adresse: "https://civitai.test/12", licence: "Civitai", commercial: false, mots: ["ink wash"] };
const monter = (depart?: Parameters<typeof CatalogueStudio>[0]["depart"]) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><CatalogueStudio depart={depart} /></QueryClientProvider>);

beforeEach(() => {
  vi.spyOn(catalogueStudioClient, "vue").mockResolvedValue(VUE);
  vi.spyOn(catalogueStudioClient, "chercher").mockResolvedValue({ trouves: [TROUVE] });
  vi.spyOn(catalogueStudioClient, "fichiers").mockResolvedValue({ fichiers: [{ nom: "encre_v2.safetensors", octets: 230e6, version: "v2" }] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("le catalogue du Studio", () => {
  it("s'ouvre sur la famille de l'étape qui le demande", async () => {
    monter({ workflow: "ltx_video", genre: "modele" });
    expect((await screen.findByRole("radio", { name: /LTX 2\.5/ })).getAttribute("aria-checked")).toBe("true");
    await waitFor(() => expect(catalogueStudioClient.chercher).toHaveBeenCalledWith("ltx", "modele", "hub", ""));
    expect(familleDe("h3_image_cle")).toBe("h3_image");
    expect(familleDe("h3_brouillon")).toBe("h3");
    expect(familleDe("recavsr")).toBeNull();
    expect(taille(30.8e9)).toBe("30,8 Go");
  });

  it("ne reçoit rien avant que la licence soit acceptée", async () => {
    const recevoir = vi.spyOn(catalogueStudioClient, "recevoir").mockResolvedValue(VUE);
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "Fichiers de Encre de Chine" }));
    const bouton = await screen.findByRole("button", { name: /Recevoir encre_v2/ }) as HTMLButtonElement;
    expect(bouton.disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    expect(bouton.disabled).toBe(false);
    fireEvent.click(bouton);
    await waitFor(() => expect(recevoir.mock.calls[0][0]).toEqual({ famille: "krea2", genre: "lora", source: "civitai", id: "12", nom: "encre_v2.safetensors", accord: true, deja: false }));
  });

  it("propose de ranger son propre téléchargement quand la page demande un compte", async () => {
    const recevoir = vi.spyOn(catalogueStudioClient, "recevoir").mockRejectedValueOnce(new RefusDuCatalogue("l'auteur demande un compte", true)).mockResolvedValue(VUE);
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "Fichiers de Encre de Chine" }));
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(await screen.findByRole("button", { name: /Recevoir encre_v2/ }));
    expect((await screen.findByRole("link", { name: "Ouvrir sa page" })).getAttribute("href")).toBe(TROUVE.adresse);
    fireEvent.click(await screen.findByRole("button", { name: "Ranger mon téléchargement" }));
    await waitFor(() => expect(recevoir.mock.calls[1][0]).toMatchObject({ deja: true, nom: "encre_v2.safetensors" }));
  });

  it("demande une confirmation avant d'effacer un fichier reçu", async () => {
    const retirer = vi.spyOn(catalogueStudioClient, "retirer").mockResolvedValue({ ...VUE, recus: [] });
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "Retirer encre.safetensors" }));
    expect(retirer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Effacer du disque" }));
    await waitFor(() => expect(retirer.mock.calls[0][0]).toBe("loras/catalogue/krea2/encre.safetensors"));
    await waitFor(() => expect(screen.queryByText("Reçus par le catalogue")).toBeNull());
  });
});
