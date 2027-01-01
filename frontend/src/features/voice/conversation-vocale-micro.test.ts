/**
 * Le micro ne reste jamais ouvert derrière un bouton fermé.
 *
 * Défaut de l'audit (2026-10-15) : `fermer()` ne pouvait pas annuler une
 * ouverture en cours — un second clic pendant la connexion, ou un démontage,
 * remettait les références à zéro, puis l'ouverture se terminait quand même et
 * réaffectait le flux et le WebSocket.
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useConversationVocale } from "./conversation-vocale";

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  voiceClient: { ecouteUrl: () => "ws://test/voice/ecoute", speakDetaille: vi.fn() },
}));

const piste = () => ({ stop: vi.fn() });
let pistes: ReturnType<typeof piste>[] = [];
let sockets: { close: ReturnType<typeof vi.fn> }[] = [];
let contextes: { close: ReturnType<typeof vi.fn> }[] = [];
let debloquer!: (flux: unknown) => void;

beforeEach(() => {
  pistes = []; sockets = []; contextes = [];
  const getUserMedia = vi.fn(() => new Promise((ok) => {
    debloquer = () => { const p = piste(); pistes.push(p); ok({ getTracks: () => [p] }); };
  }));
  Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia }, configurable: true });
  vi.stubGlobal("AudioContext", class {
    audioWorklet = { addModule: vi.fn().mockResolvedValue(undefined) };
    close = vi.fn().mockResolvedValue(undefined);
    createMediaStreamSource = () => ({ connect: vi.fn() });
    constructor() { contextes.push(this as never); }
  });
  vi.stubGlobal("AudioWorkletNode", class { port = {}; });
  vi.stubGlobal("WebSocket", class {
    static OPEN = 1; readyState = 1; binaryType = ""; onopen: (() => void) | null = null;
    onerror: (() => void) | null = null; onclose = null; onmessage = null;
    close = vi.fn(); send = vi.fn();
    constructor() { sockets.push(this as never); queueMicrotask(() => this.onopen?.()); }
  });
  URL.createObjectURL = vi.fn(() => "blob:capture");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => { vi.unstubAllGlobals(); });

const options = { onTranscription: vi.fn(), onInterruption: vi.fn(), modeContinu: "mains_libres" as const };
const laisser = () => new Promise<void>((r) => setTimeout(r, 0));

describe("ouverture du micro", () => {
  it("un second clic pendant la connexion libère le micro obtenu après coup", async () => {
    const { result } = renderHook(() => useConversationVocale(options));
    act(() => result.current.basculerContinu());   // ouvre…
    act(() => result.current.basculerContinu());   // …puis referme avant que le micro réponde
    await act(async () => { debloquer(null); await laisser(); });
    expect(pistes[0]!.stop).toHaveBeenCalled();
    expect(sockets).toHaveLength(0);               // aucun WebSocket ouvert derrière un bouton fermé
    expect(result.current.continu).toBe(false);
    expect(result.current.etat).toBe("ferme");
  });

  it("le démontage pendant la connexion libère aussi le micro", async () => {
    const { result, unmount } = renderHook(() => useConversationVocale(options));
    act(() => result.current.basculerContinu());
    unmount();
    await act(async () => { debloquer(null); await laisser(); });
    expect(pistes[0]!.stop).toHaveBeenCalled();
    expect(sockets).toHaveLength(0);
  });

  it("une ouverture menée à terme reste ouverte, et fermer libère tout", async () => {
    const { result } = renderHook(() => useConversationVocale(options));
    act(() => result.current.basculerContinu());
    await act(async () => { debloquer(null); await laisser(); await laisser(); });
    expect(sockets).toHaveLength(1);
    expect(pistes[0]!.stop).not.toHaveBeenCalled();
    act(() => result.current.basculerContinu());
    expect(pistes[0]!.stop).toHaveBeenCalled();
    expect(sockets[0]!.close).toHaveBeenCalled();
    expect(contextes[0]!.close).toHaveBeenCalled();
  });
});
