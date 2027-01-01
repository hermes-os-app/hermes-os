/** Catalogue de voix : chaque licence se lit avant d'ajouter, et la voix utilisée ne se retire pas. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { voiceClient, type CatalogueVoixDTO, type VoixCatalogue } from "@/services/client";
import { CatalogueVoix } from "./catalogue-voix";

const voix = (o: Partial<VoixCatalogue>): VoixCatalogue => ({ id: `pocket/${o.nom}`, nom: "x", libelle: "X", langue: "fr", origine: "en", licence: "CC0", octets: 6e6, ajoutee: false, retirable: false, ...o });
const catalogue = (ajoutee = false): CatalogueVoixDTO => ({
  pret: true, langues: [{ code: "fr", installee: true, octets: 2e8 }, { code: "en", installee: false, octets: 2e8 }],
  voix: [voix({ nom: "estelle", libelle: "Estelle", origine: "fr", ajoutee: true }), voix({ nom: "cosette", libelle: "Cosette", licence: "CC BY-NC 4.0", ajoutee, retirable: ajoutee })] });
const monter = (onChoisir = vi.fn(), onChange = vi.fn()) => {
  vi.spyOn(voiceClient, "catalogue").mockResolvedValue(catalogue());
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><CatalogueVoix actuelle="pocket/estelle" onChoisir={onChoisir} onChange={onChange} /></QueryClientProvider>);
  fireEvent.click(screen.getByText("Ajouter des voix"));
  return { onChoisir, onChange };
};
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("ajoute une voix, prévient l'écran, puis la laisse choisir ou retirer", async () => {
  const ajouter = vi.spyOn(voiceClient, "ajouterVoix").mockResolvedValue(catalogue(true));
  const { onChoisir, onChange } = monter();
  expect(await screen.findByText("usage commercial interdit")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Retirer Estelle" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Ajouter Cosette" }));
  await waitFor(() => expect(ajouter).toHaveBeenCalledWith("fr", "cosette"));
  fireEvent.click(await screen.findByRole("button", { name: "Utiliser Cosette" }));
  expect(onChoisir).toHaveBeenCalledWith("pocket/cosette");
  expect(onChange).toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Retirer Cosette" })).toBeTruthy();
});

it("propose d'installer la langue absente au lieu d'une liste vide", async () => {
  const installer = vi.spyOn(voiceClient, "installerLangue").mockRejectedValue(new Error("plus de place"));
  monter();
  fireEvent.click(await screen.findByRole("button", { name: "Anglais" }));
  fireEvent.click(screen.getByRole("button", { name: /^Installer/ }));
  expect(await screen.findByText("plus de place")).toBeTruthy();
  expect(installer.mock.calls[0][0]).toBe("en");
});
