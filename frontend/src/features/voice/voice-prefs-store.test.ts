/**
 * Les préférences vocales partagées : ordre des écritures, échec visible,
 * version périmée. Chaque test nomme le défaut de l'audit (2026-10-15).
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErreurVoix, voiceClient, type VoicePreferences } from "@/services/client";
import {
  DELAI_ENVOI_MS, charger, lireEtat, modifier, reessayer, reinitialiser, useVoicePrefs,
} from "./voice-prefs-store";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: { state: vi.fn(), savePreferences: vi.fn() },
}));

const base = (o: Partial<VoicePreferences> = {}): VoicePreferences => ({
  langue_dictee: "fr-FR", langue_synthese: "fr-FR", voix: "", debit: 1, hauteur: 1,
  mode_vocal: "silencieux", lire_tours_ecrits: false, moteur: "serveur", voix_serveur: "pocket/estelle",
  mot_eveil: false, revision: 1, ...o,
});
const serveur = (p = base()) => ({ preferences: p, capacites: [], ecoute: [], voix_serveur: [], moteurs: [] });

beforeEach(() => {
  vi.useFakeTimers();
  reinitialiser();
  vi.mocked(voiceClient.state).mockResolvedValue(serveur());
});
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks(); });

const laisserPasser = async () => { await vi.advanceTimersByTimeAsync(DELAI_ENVOI_MS + 5); };

describe("store des préférences vocales", () => {
  it("une rafale de modifications part en une requête, avec la révision lue", async () => {
    await charger();
    vi.mocked(voiceClient.savePreferences).mockResolvedValue({ preferences: base({ debit: 1.6, revision: 2 }) });
    modifier({ debit: 1.2 }); modifier({ debit: 1.4 }); modifier({ debit: 1.6 });
    await laisserPasser();
    expect(voiceClient.savePreferences).toHaveBeenCalledTimes(1);
    expect(voiceClient.savePreferences).toHaveBeenCalledWith({ debit: 1.6 }, 1);
    expect(lireEtat().enregistrement).toBe("confirme");
  });

  it("une réponse ancienne n'écrase pas une modification plus récente", async () => {
    await charger();
    let premiere!: (v: { preferences: VoicePreferences }) => void;
    vi.mocked(voiceClient.savePreferences)
      .mockImplementationOnce(() => new Promise((r) => { premiere = r; }))
      .mockResolvedValueOnce({ preferences: base({ debit: 1.9, revision: 3 }) });
    modifier({ debit: 1.2 });
    await laisserPasser();                      // la requête A part
    modifier({ debit: 1.9 });                   // l'opérateur bouge pendant A
    premiere({ preferences: base({ debit: 1.2, revision: 2 }) });
    await vi.advanceTimersByTimeAsync(0);
    expect(lireEtat().prefs?.debit).toBe(1.9);  // jamais revenue à 1,2
    await laisserPasser();
    expect(lireEtat().prefs?.debit).toBe(1.9);
    expect(lireEtat().enregistrement).toBe("confirme");
    // B part sur la révision que A a rendue : l'ordre est celui des modifications.
    expect(vi.mocked(voiceClient.savePreferences).mock.calls[1]).toEqual([{ debit: 1.9 }, 2]);
  });

  it("un échec reste visible, l'état édité n'est pas perdu, et « réessayer » renvoie", async () => {
    await charger();
    vi.mocked(voiceClient.savePreferences)
      .mockRejectedValueOnce(new ErreurVoix(500, "préférences non enregistrées"))
      .mockResolvedValueOnce({ preferences: base({ mode_vocal: "reponses", revision: 2 }) });
    modifier({ mode_vocal: "reponses" });
    await laisserPasser();
    expect(lireEtat().enregistrement).toBe("echec");
    expect(lireEtat().erreurEnregistrement).toMatch(/pas pu enregistrer/);
    expect(lireEtat().prefs?.mode_vocal).toBe("reponses");   // toujours affiché
    await act(async () => { await reessayer(); });
    expect(lireEtat().enregistrement).toBe("confirme");
    expect(vi.mocked(voiceClient.savePreferences).mock.calls[1]![0]).toEqual({ mode_vocal: "reponses" });
  });

  it("une révision périmée (409) relit le serveur puis renvoie la modification, une fois", async () => {
    await charger();
    vi.mocked(voiceClient.savePreferences)
      .mockRejectedValueOnce(new ErreurVoix(409, "modifiées ailleurs", 5))
      .mockResolvedValueOnce({ preferences: base({ debit: 1.3, hauteur: 0.8, revision: 6 }) });
    vi.mocked(voiceClient.state).mockResolvedValueOnce(serveur(base({ hauteur: 0.8, revision: 5 })));
    modifier({ debit: 1.3 });
    await laisserPasser();
    expect(vi.mocked(voiceClient.savePreferences).mock.calls[1]).toEqual([{ debit: 1.3 }, 5]);
    expect(lireEtat().prefs).toMatchObject({ debit: 1.3, hauteur: 0.8, revision: 6 });
  });

  it("sans état serveur, rien n'est envoyé : on n'écrase pas des réglages inconnus", async () => {
    vi.mocked(voiceClient.state).mockRejectedValue(new Error("502"));
    await charger();
    expect(lireEtat().chargement).toBe("erreur");
    modifier({ debit: 1.5 });
    await laisserPasser();
    expect(voiceClient.savePreferences).not.toHaveBeenCalled();
  });

  it("deux composants voient la même copie : l'Assistant lit ce que le Voice Center règle", async () => {
    const a = renderHook(() => useVoicePrefs());
    const b = renderHook(() => useVoicePrefs());
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    vi.mocked(voiceClient.savePreferences).mockResolvedValue({ preferences: base({ mode_vocal: "mains_libres", revision: 2 }) });
    act(() => a.result.current.modifier({ mode_vocal: "mains_libres" }));
    expect(b.result.current.prefs?.mode_vocal).toBe("mains_libres");
    await act(async () => { await laisserPasser(); });
    expect(voiceClient.state).toHaveBeenCalledTimes(1);   // un seul chargement
  });

  it("la modification survit au démontage du composant qui l'a faite", async () => {
    const a = renderHook(() => useVoicePrefs());
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    vi.mocked(voiceClient.savePreferences).mockResolvedValue({ preferences: base({ debit: 1.7, revision: 2 }) });
    act(() => a.result.current.modifier({ debit: 1.7 }));
    a.unmount();                                  // on passe à l'Assistant avant 300 ms
    await laisserPasser();
    expect(voiceClient.savePreferences).toHaveBeenCalledWith({ debit: 1.7 }, 1);
  });
});
