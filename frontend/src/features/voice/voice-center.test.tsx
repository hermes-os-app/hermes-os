/**
 * Voice Center : des contrôles qui suivent ce que le moteur applique, un échec
 * d'enregistrement qui se voit, et aucune valeur inventée sans serveur.
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErreurVoix, voiceClient, type EtatMoteur, type VoicePreferences } from "@/services/client";
import { DELAI_ENVOI_MS, reinitialiser } from "./voice-prefs-store";
import { VoiceCenter } from "./voice-center";

// Le Studio a son propre test et son propre QueryClient ; ici on ne teste que les réglages.
vi.mock("./studio-voix", () => ({ StudioVoix: () => null }));
vi.mock("./outils-voix", () => ({ OutilsVoix: () => null, TestMicro: () => null, Diagnostics: () => null }));
vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: { state: vi.fn(), savePreferences: vi.fn(), speakDetaille: vi.fn() },
}));

const prefs = (o: Partial<VoicePreferences> = {}): VoicePreferences => ({
  langue_dictee: "fr-FR", langue_synthese: "fr-FR", voix: "", debit: 1, hauteur: 1,
  mode_vocal: "reponses", lire_tours_ecrits: false, moteur: "serveur",
  voix_serveur: "pocket/estelle", mot_eveil: false, revision: 1, ...o,
});
const moteur = (id: string, nom: string, debit: boolean, limites: Record<string, string>): EtatMoteur => ({
  id, nom, genre: "synthese", ou: "serveur", statut: "disponible", detail: "ok", limites,
  capacites: {
    debit, hauteur: false, style: false, streaming: false, annulation: false,
    voix_predefinies: true, conception: false, clonage: false, langues: ["fr", "en"],
  },
});
const etat = (p = prefs()) => ({
  preferences: p, capacites: [], ecoute: [],
  voix_serveur: [
    { id: "pocket/estelle", famille: "pocket" as const, nom: "Estelle", debit_reglable: true },
    { id: "profil/0123456789abcdef0123456789abcdef", famille: "profil" as const, nom: "Voix assurée", debit_reglable: true },
  ],
  moteurs: [
    moteur("pocket_tts", "Pocket TTS", true, { hauteur: "Pocket TTS n'expose pas de réglage de hauteur." }),
  ],
});

beforeEach(() => { vi.useFakeTimers(); reinitialiser(); });
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks(); });

const monter = async () => {
  render(<VoiceCenter />);
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
};

describe("VoiceCenter", () => {
  it("sans état serveur : une alerte avec « Réessayer », et aucun réglage inventé", async () => {
    vi.mocked(voiceClient.state).mockRejectedValue(new Error("502 Bad Gateway"));
    await monter();
    expect(screen.getByRole("alert").textContent).toMatch(/n'ont pas pu être lus/);
    expect(screen.queryByLabelText("Débit")).toBeNull();
    expect(screen.queryByRole("group", { name: "Mode vocal de la conversation" })).toBeNull();
  });

  it.each(["pocket/estelle", "profil/0123456789abcdef0123456789abcdef"])("le débit est actif, la hauteur non, avec la raison du moteur : %s", async (voix) => {
    vi.mocked(voiceClient.state).mockResolvedValue(etat(prefs({ voix_serveur: voix })));
    await monter();
    expect((screen.getByLabelText("Débit") as HTMLInputElement).disabled).toBe(false);
    expect((screen.getByLabelText("Hauteur") as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByText("Pocket TTS n'expose pas de réglage de hauteur.")).toBeTruthy();
  });

  it("le mode vocal est une seule commande, envoyée au serveur", async () => {
    vi.mocked(voiceClient.state).mockResolvedValue(etat());
    vi.mocked(voiceClient.savePreferences).mockResolvedValue({ preferences: prefs({ mode_vocal: "silencieux", revision: 2 }) });
    await monter();
    fireEvent.click(screen.getByRole("button", { name: /Silencieux/ }));
    await act(async () => { await vi.advanceTimersByTimeAsync(DELAI_ENVOI_MS + 5); });
    expect(voiceClient.savePreferences).toHaveBeenCalledWith({ mode_vocal: "silencieux" }, 1);
    expect(screen.getByRole("button", { name: /Silencieux/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("un enregistrement refusé reste visible, la valeur éditée reste affichée", async () => {
    vi.mocked(voiceClient.state).mockResolvedValue(etat());
    vi.mocked(voiceClient.savePreferences).mockRejectedValue(new ErreurVoix(500, "préférences non enregistrées"));
    await monter();
    fireEvent.click(screen.getByRole("button", { name: /Mains libres/ }));
    await act(async () => { await vi.advanceTimersByTimeAsync(DELAI_ENVOI_MS + 5); });
    expect(screen.getByText("non enregistré")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/pas pu enregistrer/);
    expect(screen.getByRole("button", { name: /Mains libres/ }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByText("enregistré")).toBeNull();
  });

  it("le moteur effectif n'affiche rien tant qu'aucun son n'est parti", async () => {
    vi.mocked(voiceClient.state).mockResolvedValue(etat());
    await monter();
    expect(screen.getByTestId("moteur-effectif").textContent).toBe("—");
  });

  it("la chaîne dit la voix par son nom, jamais par l'identifiant du profil", async () => {
    const id = "profil/8a621fb0c6714c16a34cb811bb77813e";
    vi.mocked(voiceClient.state).mockResolvedValue({
      ...etat(prefs({ voix_serveur: id })), voix_serveur: [{ id, famille: "profil" as const, nom: "Voix assurée", debit_reglable: true }],
      ecoute: [{ nom: "silero-vad", genre: "detection", ou: "serveur", disponible: true, detail: "" }],
    });
    await monter();
    const chaine = screen.getByRole("region", { name: "Chaîne du son" });
    expect(chaine.textContent).toContain("Voix assurée");
    expect(chaine.textContent).toContain("au silence");
    expect(chaine.textContent).not.toMatch(/8a621fb0|silero/);
  });

  it("la langue de dictée et celle de synthèse sont deux réglages", async () => {
    vi.mocked(voiceClient.state).mockResolvedValue(etat());
    vi.mocked(voiceClient.savePreferences).mockResolvedValue({ preferences: prefs({ langue_synthese: "en-US", revision: 2 }) });
    await monter();
    fireEvent.change(screen.getByLabelText(/^Langue de synthèse/), { target: { value: "en-US" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(DELAI_ENVOI_MS + 5); });
    // Seule la synthèse change : la dictée n'est pas touchée.
    expect(vi.mocked(voiceClient.savePreferences).mock.calls[0]![0]).toEqual({ langue_synthese: "en-US" });
  });
});
