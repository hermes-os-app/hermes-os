/**
 * Outils avancés : le dictionnaire n'enregistre pas sans changement, le labo
 * exige deux voix, un diagnostic non joué se lit « non mesuré ».
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { studioClient, voiceClient, type EtatMoteur } from "@/services/client";
import { Diagnostics, OutilsVoix, TestMicro } from "./outils-voix";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: {
    prononciation: vi.fn(), enregistrerPrononciation: vi.fn(), contextes: vi.fn(),
    enregistrerContextes: vi.fn(), reglagesMoteurs: vi.fn(), enregistrerReglagesMoteur: vi.fn(),
    reinitialiserReglagesMoteur: vi.fn(), labo: vi.fn(), diagnostic: vi.fn(), transcribe: vi.fn(),
  },
}));

const voix = [
  { id: "pocket/alba", famille: "pocket" as const, nom: "a", debit_reglable: false },
  { id: "pocket/estelle", famille: "pocket" as const, nom: "Estelle", debit_reglable: true },
];
const moteur = { id: "pocket_tts", nom: "Pocket TTS", statut: "non_verifie" } as EtatMoteur;

// Chaque outil est replié et n'est monté qu'ouvert (2026-12-26) : les essais les déplient tous, dans l'ordre de l'écran.
const deplier = () => screen.getAllByRole("button", { expanded: false }).forEach((b) => fireEvent.click(b));
const monter = (liste: React.ComponentProps<typeof OutilsVoix>["voix"] = voix) => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OutilsVoix voix={liste} moteurs={[moteur]} /><TestMicro /><Diagnostics moteurs={[moteur]} />
    </QueryClientProvider>);
  deplier();
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(studioClient, "voix").mockResolvedValue({
    voix: [{ id: "drama/chaine", nom: "Voix de la chaîne", langue: "fr" }, { id: "drama/rupert", nom: "Rupert", langue: "en" }],
    defaut: "drama/chaine" });
  vi.mocked(voiceClient.prononciation).mockResolvedValue({ revision: 3, regles: [] });
  vi.mocked(voiceClient.contextes).mockResolvedValue({ noms: ["nuit"], contextes: {} });
  vi.mocked(voiceClient.reglagesMoteurs).mockResolvedValue({
    schema: { pocket_tts: [{ cle: "temperature", libelle: "Expressivité", min: 0, max: 1.5, pas: 0.05, defaut: 0.3, aide: "x", entier: false }] },
    valeurs: { pocket_tts: { temperature: 0.3 } },
  });
});

describe("Outils vocaux", () => {
  it("une voix créée se cite par son profil dans un contexte (le serveur refuse profil/<id> en voix préréglée)", async () => {
    vi.mocked(voiceClient.contextes).mockResolvedValue({ noms: ["briefing"], contextes: {} });
    vi.mocked(voiceClient.enregistrerContextes).mockResolvedValue({ contextes: {} });
    const profil = { id: "profil/" + "a".repeat(32), famille: "profil" as never, nom: "posée", debit_reglable: false };
    monter([...voix, profil]);
    expect(await screen.findAllByRole("option", { name: "posée" })).not.toHaveLength(0);
    fireEvent.change(await screen.findByLabelText("voix briefing"), { target: { value: profil.id } });
    fireEvent.click(screen.getAllByRole("button", { name: "Enregistrer" })[1]!);
    await waitFor(() => expect(voiceClient.enregistrerContextes).toHaveBeenCalledWith(
      { briefing: expect.objectContaining({ profil_id: "a".repeat(32), voix_serveur: null }) }));
  });

  it("le briefing peut prendre une voix du Studio, son profil reste en repli, et les autres contextes ne la voient pas", async () => {
    vi.mocked(voiceClient.contextes).mockResolvedValue({ noms: ["briefing", "nuit"],
      contextes: { briefing: { voix_serveur: null, debit: null, profil_id: "a".repeat(32) } } });
    vi.mocked(voiceClient.enregistrerContextes).mockResolvedValue({ contextes: {} });
    monter();
    expect(await screen.findAllByRole("option", { name: "Studio : Voix de la chaîne" })).toHaveLength(1);
    expect(screen.queryByRole("option", { name: "Studio : Rupert" })).toBeNull();
    fireEvent.change(screen.getByLabelText("voix briefing"), { target: { value: "drama/chaine" } });
    expect(screen.getByLabelText("voix briefing")).toHaveValue("drama/chaine");
    fireEvent.click(screen.getAllByRole("button", { name: "Enregistrer" })[1]!);
    await waitFor(() => expect(voiceClient.enregistrerContextes).toHaveBeenCalledWith(
      { briefing: { voix_serveur: "drama/chaine", debit: null, profil_id: "a".repeat(32) } }));
  });

  it("le réglage d'un moteur n'est envoyé qu'après un changement, avec la valeur éditée", async () => {
    vi.mocked(voiceClient.enregistrerReglagesMoteur).mockResolvedValue({ valeurs: { temperature: 0.6 } });
    monter();
    const curseur = await screen.findByLabelText("Expressivité");
    fireEvent.change(curseur, { target: { value: "0.6" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Enregistrer" })[2]!);
    await waitFor(() => expect(voiceClient.enregistrerReglagesMoteur).toHaveBeenCalledWith("pocket_tts", { temperature: 0.6 }));
  });

  it("le dictionnaire envoie la révision lue et les règles éditées", async () => {
    vi.mocked(voiceClient.enregistrerPrononciation).mockResolvedValue({ revision: 4, regles: [] });
    monter();
    const enregistrer = screen.getAllByRole("button", { name: "Enregistrer" })[0]!;
    expect(enregistrer).toBeDisabled();
    fireEvent.click(await screen.findByRole("button", { name: "Ajouter une règle" }));
    fireEvent.change(screen.getByLabelText("motif 1"), { target: { value: "GPU" } });
    fireEvent.change(screen.getByLabelText("lecture 1"), { target: { value: "gé pé u" } });
    fireEvent.click(enregistrer);
    await waitFor(() => expect(voiceClient.enregistrerPrononciation).toHaveBeenCalledWith(
      [expect.objectContaining({ motif: "GPU", remplacement: "gé pé u" })], 3));
  });

  it("le labo exige deux voix avant de comparer", async () => {
    monter();
    const comparer = screen.getByRole("button", { name: "Comparer" });
    expect(comparer).toBeDisabled();
    fireEvent.change(screen.getByLabelText("voix A"), { target: { value: "pocket/alba" } });
    expect(comparer).toBeDisabled();
    fireEvent.change(screen.getByLabelText("voix B"), { target: { value: "pocket/estelle" } });
    expect(comparer).toBeEnabled();
  });

  it("un diagnostic non joué s'affiche « non mesuré », pas OK", async () => {
    vi.mocked(voiceClient.diagnostic).mockResolvedValue({
      moteur: "pocket_tts", nom: "Pocket TTS",
      etapes: { statut: { resultat: "non_verifie", detail: "jamais installé" }, synthese_essai: "non mesuré", latence_s: "non mesuré" } });
    monter();
    fireEvent.click(screen.getByRole("button", { name: "Essayer Pocket TTS" }));
    const bloc = await screen.findByTestId("diag-pocket_tts");
    expect(bloc.textContent).toContain("non mesuré");
    expect(bloc.textContent).not.toMatch(/\btrue\b/);
  });

  it("un micro refusé le dit au lieu de rester muet", async () => {
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true, value: { getUserMedia: vi.fn().mockRejectedValue(new Error("NotAllowedError")) } });
    monter();
    fireEvent.click(screen.getByRole("button", { name: "Tester le micro" }));
    expect(await screen.findByText(/Micro refusé ou introuvable : NotAllowedError/)).toBeInTheDocument();
  });
});
