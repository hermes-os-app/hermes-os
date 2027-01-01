/**
 * Studio de voix : un clonage ne se crée pas sans consentement coché, et une
 * installation non épinglée ne part pas sans accord explicite.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { voiceClient, type InstallationMoteurDTO } from "@/services/client";
import { StudioVoix } from "./studio-voix";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: {
    profils: vi.fn(), creerProfil: vi.fn(), installation: vi.fn(), installer: vi.fn(),
    profilParDefaut: vi.fn(), dupliquerProfil: vi.fn(), supprimerProfil: vi.fn(),
    poserReference: vi.fn(), creerLaVoix: vi.fn(), tache: vi.fn(),
    importerProfil: vi.fn(), urlExport: (id: string) => `/x/${id}`,
  },
}));

const installation = (o: Partial<InstallationMoteurDTO> = {}): InstallationMoteurDTO => ({
  moteur: "qwen3_tts", nom: "Qwen3-TTS", installable: true, epingle: false,
  statut: "non_installe", journal: [], environnement: "non_prepare", ...o,
});

const monter = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <StudioVoix />
  </QueryClientProvider>);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(voiceClient.profils).mockResolvedValue({ profils: [] });
  vi.mocked(voiceClient.installation).mockResolvedValue(installation());
});

describe("Studio de voix", () => {
  it("le clonage reste bloqué tant que le consentement n'est pas coché", async () => {
    monter();
    fireEvent.click(screen.getByRole("button", { name: /^Créer une voix/ }));
    fireEvent.change(screen.getByLabelText("nom du profil"), { target: { value: "Clone" } });
    fireEvent.change(screen.getByLabelText("origine"), { target: { value: "echantillon" } });
    const creer = screen.getByRole("button", { name: "Créer la voix" });
    expect(creer).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(creer).toBeEnabled();
  });

  it("l'installation non épinglée exige un accord, puis le transmet", async () => {
    vi.mocked(voiceClient.installer).mockResolvedValue({
      tache: { id: "t", genre: "installation", statut: "en_cours", erreur: null, resultat: null } });
    monter();
    // Deux cartes d'installation (Qwen3-TTS puis Pocket TTS, 2026-10-28) : la première est celle de Qwen3-TTS.
    const installer = (await screen.findAllByRole("button", { name: "Installer" }))[0];
    expect(installer).toBeDisabled();
    fireEvent.click(screen.getAllByLabelText(/J'accepte une installation non épinglée/)[0]);
    fireEvent.click(installer);
    await waitFor(() => expect(voiceClient.installer).toHaveBeenCalledWith("qwen3_tts", true));
  });

  it("« Utiliser cette voix » change vraiment la voix du serveur (l'ancien « Par défaut » n'était lu par rien)", async () => {
    vi.mocked(voiceClient.profilParDefaut).mockResolvedValue({} as never);
    const id = "b".repeat(32);
    vi.mocked(voiceClient.profils).mockResolvedValue({ profils: [{
      id, nom: "Grave", origine: "description", description: "", par_defaut: false, consentement: null,
      reference: { duree_s: 9.4 } as never, rendus: { pocket_tts: { statut: "pret" } as never }, cree_le: "2026-10-15" }] });
    const choisir = vi.fn();
    render(<QueryClientProvider client={new QueryClient()}><StudioVoix actuelle="pocket/estelle" onChoisir={choisir} /></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Utiliser cette voix" }));
    expect(choisir).toHaveBeenCalledWith(`profil/${id}`);
  });

  it("un profil sans référence ne prétend pas en avoir une", async () => {
    vi.mocked(voiceClient.profils).mockResolvedValue({ profils: [{
      id: "a".repeat(32), nom: "Alice", origine: "description", description: "douce", par_defaut: false,
      consentement: null, reference: null, rendus: {}, cree_le: "2026-10-15" }] });
    monter();
    expect(await screen.findByText("Aucune référence audio.")).toBeInTheDocument();
    expect(document.querySelector("audio")).toBeNull();
  });
});
