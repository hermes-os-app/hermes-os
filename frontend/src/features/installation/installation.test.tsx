/** Installation : rien ne se télécharge sans avoir montré sa licence, et « prêt » n'est jamais « présent ». */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installationClient, type ElementInstallation, type VueInstallation } from "@/services/client";
import { AccueilInstallation } from "./accueil-installation";
import { EtatInstallation, duree, geste, go } from "./etat-installation";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  installationClient: { etat: vi.fn(), installer: vi.fn(), lot: vi.fn(), arreter: vi.fn(), retirer: vi.fn(), redemarrer: vi.fn(), accueilVu: vi.fn(), sePresenter: vi.fn() },
}));

const el = (o: Partial<ElementInstallation> = {}): ElementInstallation => ({
  id: "ocr", nom: "LightOnOCR", sert_a: "lire un scan", groupe: "modele", etat: "absent", detail: "", octets: 1.1e9, licence: "Apache-2.0",
  lien: "https://exemple.org/l", memoire: "", condition: "", page: null, installable: true, essayable: true, retirable: false, ...o });
const vue = (o: Partial<VueInstallation> = {}): VueInstallation => ({
  paquet: true, accueil: true, identite: { prenom: "", ville: "" }, elements: [el()], file: [], courant: null, lot: "", accueil_vu: false, pret: false, proposition: null,
  lots: { base: { octets: 1.9e9, elements: [] }, essentiel: { octets: 6e9, elements: [] }, complet: { octets: 1.2e10, elements: [] }, studio: { octets: 7.8e10, elements: [] } }, ...o });
const monter = (ui: React.ReactNode, v: VueInstallation) => {
  vi.mocked(installationClient.etat).mockResolvedValue(v);
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
};
beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("EtatInstallation", () => {
  it("montre la licence avant de télécharger", async () => {
    vi.mocked(installationClient.installer).mockResolvedValue(vue());
    monter(<EtatInstallation />, vue());
    fireEvent.click(await screen.findByRole("button", { name: "Installer LightOnOCR" }));
    expect(installationClient.installer).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Apache-2.0" }).getAttribute("href")).toBe("https://exemple.org/l");
    fireEvent.click(screen.getByRole("button", { name: "Installer" }));
    await waitFor(() => expect(installationClient.installer).toHaveBeenCalledWith(["ocr"], []));
  });

  it("une licence à condition se confirme mot pour mot", async () => {
    vi.mocked(installationClient.installer).mockResolvedValue(vue());
    monter(<EtatInstallation />, vue({ elements: [el({ condition: "Je confirme avoir le droit." })] }));
    fireEvent.click(await screen.findByRole("button", { name: "Installer LightOnOCR" }));
    expect(screen.getByText("Je confirme avoir le droit.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "J'ai compris, installer" }));
    await waitFor(() => expect(installationClient.installer).toHaveBeenCalledWith(["ocr"], ["ocr"]));
  });

  it("retirer demande une confirmation", async () => {
    vi.mocked(installationClient.retirer).mockResolvedValue(vue());
    monter(<EtatInstallation />, vue({ elements: [el({ etat: "pret", retirable: true })] }));
    fireEvent.click(await screen.findByRole("button", { name: "Retirer LightOnOCR" }));
    expect(installationClient.retirer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Effacer" }));
    await waitFor(() => expect(installationClient.retirer).toHaveBeenCalledWith("ocr"));
  });

  it("chaque état a son geste", () => {
    expect(["absent", "echec", "attente", "a_essayer", "en_cours", "impossible"].map((etat) => geste(el({ etat: etat as ElementInstallation["etat"] }))))
      .toEqual(["Installer", "Réparer", "Réessayer", "Essayer", null, null]);
    expect([go(0), go(1.1e9), go(2.8e10)]).toEqual(["", "1,1 Go", "28 Go"]);
    expect([duree(null), duree(30), duree(600), duree(7200)]).toEqual(["", "environ une minute", "environ 10 min", "environ 2 h"]);
  });
});

describe("AccueilInstallation", () => {
  it("« Essentiel » ne promet pas l'Atelier à un PC qui ne peut pas l'avoir", async () => {
    monter(<AccueilInstallation />, vue({ elements: [el({ id: "agent", nom: "Hermes Agent", etat: "impossible" })] }));
    expect(await screen.findByText(/L'Atelier demande une carte graphique/)).toBeTruthy();
    cleanup();
    monter(<AccueilInstallation />, vue({ elements: [el({ id: "agent", nom: "Hermes Agent" })] }));
    expect(await screen.findByText(/^Dialogue, Atelier, mémoire, lecture de documents\./)).toBeTruthy();
  });

  it("demande le prénom et la ville, sans les exiger", async () => {
    vi.mocked(installationClient.sePresenter).mockResolvedValue(vue({ identite: { prenom: "Anna", ville: "Lyon" } }));
    monter(<AccueilInstallation />, vue({ paquet: false }));
    fireEvent.change(await screen.findByLabelText("Ton prénom"), { target: { value: "Anna" } });
    fireEvent.change(screen.getByLabelText("Ta ville, pour la météo"), { target: { value: "Lyon" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(installationClient.sePresenter).toHaveBeenCalledWith("Anna", "Lyon"));
    expect(await screen.findByText("C'est noté")).toBeInTheDocument();
  });

  it("ne propose pas le Studio à une carte qui ne peut pas le faire", async () => {
    monter(<AccueilInstallation />, vue({ elements: [el({ id: "studio", etat: "impossible" })] }));
    expect(await screen.findByText(/^En plus : voix/)).toBeInTheDocument();
    expect(screen.queryByText("Avec Studio")).toBeNull();
  });

  it("n'apparaît pas sur une copie qui a déjà servi", async () => {
    monter(<AccueilInstallation />, vue({ paquet: false, accueil: false }));
    await waitFor(() => expect(installationClient.etat).toHaveBeenCalled());
    expect(screen.queryByTestId("accueil-installation")).toBeNull();
  });

  it("propose les quatre choix, puis suit le téléchargement", async () => {
    vi.mocked(installationClient.lot).mockResolvedValue(vue({ lot: "essentiel", file: ["a", "b"], courant: {
      id: "a", nom: "Modèle principal", etape: "installation", debut: 0, fait: 7e9, total: 2.8e10, debit: 5e7, reste_s: 420, journal: [] } }));
    monter(<AccueilInstallation />, vue());
    fireEvent.click(await screen.findByRole("button", { name: "Installer essentiel" }));
    expect((await screen.findByRole("progressbar")).getAttribute("aria-valuenow")).toBe("25");
    expect(screen.getByText("7,0 Go sur 28 Go, 50 Mo/s, environ 7 min")).toBeTruthy();
  });

  it("ne dit prêt et n'ouvre les trois essais que sur preuve", async () => {
    monter(<AccueilInstallation />, vue({ lot: "essentiel", pret: true }));
    expect(await screen.findByText("Hermes OS est prêt")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Essayer" })).toHaveLength(3);
  });
});
