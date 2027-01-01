/**
 * La lecture audio du Voice Center : une demande devenue obsolète ne joue
 * jamais, un seul lecteur à la fois, aucune URL ne reste ouverte.
 *
 * Chaque test nomme le défaut de l'audit du 2026-10-15 qu'il empêche.
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { voiceClient } from "@/services/client";
import { useSynthese } from "./use-voice";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: { speakDetaille: vi.fn() },
}));

interface Faux { play: ReturnType<typeof vi.fn>; pause: ReturnType<typeof vi.fn>; onended: (() => void) | null; onerror: (() => void) | null; url: string }
let lecteurs: Faux[] = [];
let crees: string[] = [];
let revoques: string[] = [];
let n = 0;

const reponse = (voix = "pocket/estelle", extra = {}) =>
  ({ audio: new Blob(["RIFF"]), voix, langue: "fr", repli: "", langueRepli: "", ...extra });

/** Une requête que le test débloque à la main, et dont il voit l'annulation. */
function enAttente() {
  let ok!: (v: ReturnType<typeof reponse>) => void;
  let ko!: (e: unknown) => void;
  const signal: { current?: AbortSignal } = {};
  const promesse = new Promise<ReturnType<typeof reponse>>((res, rej) => { ok = res; ko = rej; });
  return { promesse, ok, ko, signal };
}

beforeEach(() => {
  lecteurs = []; crees = []; revoques = []; n = 0;
  vi.stubGlobal("Audio", class {
    onended: (() => void) | null = null;
    onerror: (() => void) | null = null;
    play = vi.fn().mockResolvedValue(undefined);
    pause = vi.fn();
    url: string;
    constructor(url: string) { this.url = url; lecteurs.push(this as unknown as Faux); }
  });
  URL.createObjectURL = vi.fn(() => { const u = `blob:${++n}`; crees.push(u); return u; });
  URL.revokeObjectURL = vi.fn((u: string) => { revoques.push(u); });
});
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

const vide = () => new Promise<void>((r) => setTimeout(r, 0));

describe("useSynthese", () => {
  it("une synthèse qui revient après « Couper » ne joue pas et ne laisse aucune URL", async () => {
    const r = enAttente();
    vi.mocked(voiceClient.speakDetaille).mockImplementation((_t, s) => { r.signal.current = s; return r.promesse; });
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    act(() => result.current.dire("Bonjour"));
    act(() => result.current.taire());
    expect(r.signal.current?.aborted).toBe(true);
    await act(async () => { r.ok(reponse()); await vide(); });
    expect(lecteurs).toHaveLength(0);
    expect(crees).toHaveLength(0);
    expect(result.current.parle).toBe(false);
  });

  it("deux « Écouter » rapprochés : un seul lecteur, le dernier ; l'ancien est jeté", async () => {
    const a = enAttente(); const b = enAttente();
    vi.mocked(voiceClient.speakDetaille).mockReturnValueOnce(a.promesse).mockReturnValueOnce(b.promesse);
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    act(() => result.current.dire("un"));
    act(() => result.current.dire("deux"));
    await act(async () => { b.ok(reponse()); await vide(); });
    await act(async () => { a.ok(reponse()); await vide(); });
    expect(lecteurs).toHaveLength(1);
    expect(lecteurs[0]!.play).toHaveBeenCalledTimes(1);
  });

  it("couper pendant la lecture arrête le son et libère l'URL", async () => {
    vi.mocked(voiceClient.speakDetaille).mockResolvedValue(reponse());
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    await act(async () => { result.current.dire("Bonjour"); await vide(); });
    expect(result.current.parle).toBe(true);
    act(() => result.current.taire());
    expect(lecteurs[0]!.pause).toHaveBeenCalled();
    expect(revoques).toEqual(crees);
    expect(result.current.parle).toBe(false);
  });

  it("la fin naturelle libère l'URL", async () => {
    vi.mocked(voiceClient.speakDetaille).mockResolvedValue(reponse());
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    await act(async () => { result.current.dire("Bonjour"); await vide(); });
    act(() => lecteurs[0]!.onended?.());
    expect(revoques).toEqual(crees);
    expect(result.current.parle).toBe(false);
  });

  it("le démontage pendant une requête l'annule et ne joue rien", async () => {
    const r = enAttente();
    vi.mocked(voiceClient.speakDetaille).mockImplementation((_t, s) => { r.signal.current = s; return r.promesse; });
    const { result, unmount } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    act(() => result.current.dire("Bonjour"));
    unmount();
    expect(r.signal.current?.aborted).toBe(true);
    await act(async () => { r.ok(reponse()); await vide(); });
    expect(lecteurs).toHaveLength(0);
  });

  it("le démontage pendant la lecture libère l'URL", async () => {
    vi.mocked(voiceClient.speakDetaille).mockResolvedValue(reponse());
    const { result, unmount } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    await act(async () => { result.current.dire("Bonjour"); await vide(); });
    unmount();
    expect(revoques).toEqual(crees);
  });

  it("le moteur effectif n'est posé qu'une fois le son lancé, et nomme la voix réelle", async () => {
    const r = enAttente();
    vi.mocked(voiceClient.speakDetaille).mockReturnValue(r.promesse);
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    expect(result.current.moteurEffectif).toBeNull();
    act(() => result.current.dire("Bonjour"));
    expect(result.current.moteurEffectif).toBeNull();
    await act(async () => { r.ok(reponse("pocket/estelle", { repli: "pocket/absente indisponible" })); await vide(); });
    expect(result.current.moteurEffectif).toBe("serveur");
    expect(result.current.voixEffective).toBe("pocket/estelle");
    expect(result.current.repli).toContain("pocket/absente");
  });

  it("un refus d'autoplay n'est pas pris pour une panne du serveur", async () => {
    vi.mocked(voiceClient.speakDetaille).mockResolvedValue(reponse());
    vi.stubGlobal("Audio", class {
      onended = null; onerror = null; pause = vi.fn();
      play = vi.fn().mockRejectedValue(Object.assign(new Error("x"), { name: "NotAllowedError" }));
    });
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak, getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn() });
    vi.stubGlobal("SpeechSynthesisUtterance", class {});
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    await act(async () => { result.current.dire("Bonjour"); await vide(); });
    expect(speak).not.toHaveBeenCalled();
    expect(result.current.repli).toContain("bloqué");
    expect(result.current.moteurEffectif).toBeNull();
    expect(revoques).toEqual(crees);
  });

  it("une vraie panne du serveur retombe sur le navigateur et le dit", async () => {
    vi.mocked(voiceClient.speakDetaille).mockRejectedValue(new Error("503 aucune voix"));
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak, getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn() });
    vi.stubGlobal("SpeechSynthesisUtterance", class { onstart = null; onend = null; onerror = null; });
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    await act(async () => { result.current.dire("Bonjour"); await vide(); });
    expect(speak).toHaveBeenCalledTimes(1);
    expect(result.current.moteurEffectif).toBe("navigateur");
    expect(result.current.repli).toContain("navigateur");
  });

  it("le repli navigateur d'une demande coupée entre-temps ne parle pas", async () => {
    const r = enAttente();
    vi.mocked(voiceClient.speakDetaille).mockReturnValue(r.promesse);
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak, getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn() });
    vi.stubGlobal("SpeechSynthesisUtterance", class {});
    const { result } = renderHook(() => useSynthese("", 1, 1, "serveur"));
    act(() => result.current.dire("Bonjour"));
    act(() => result.current.taire());
    await act(async () => { r.ko(new Error("503")); await vide(); });
    expect(speak).not.toHaveBeenCalled();
  });
});
