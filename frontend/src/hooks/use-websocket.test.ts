/** Un rappel recréé à chaque rendu ne rouvre pas la socket (2026-09-30).
 *
 *  La Benchmark Suite passait `onEvent` en littéral : chaque rendu
 *  refermait sa socket et en ouvrait une autre, et le panneau restait sur
 *  « WS déconnecté » alors que le flux marchait partout ailleurs. */
import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useWebSocket } from "./use-websocket";

class FausseSocket {
  static ouvertes: FausseSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  fermee = false;
  constructor(public url: string) {
    FausseSocket.ouvertes.push(this);
  }
  close() {
    this.fermee = true;
    this.onclose?.();
  }
}

describe("useWebSocket", () => {
  beforeEach(() => {
    FausseSocket.ouvertes = [];
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FausseSocket);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("garde la même socket quand onEvent change à chaque rendu", () => {
    const { rerender } = renderHook(() => useWebSocket({ onEvent: () => {} }));
    rerender();
    rerender();
    expect(FausseSocket.ouvertes).toHaveLength(1);
    expect(FausseSocket.ouvertes[0].fermee).toBe(false);
  });

  it("ne programme aucune reconnexion après le démontage", () => {
    const { unmount } = renderHook(() => useWebSocket({}));
    unmount();
    vi.advanceTimersByTime(10_000);
    expect(FausseSocket.ouvertes).toHaveLength(1);
  });

  it("transmet les messages au rappel le plus récent", () => {
    const vus: string[] = [];
    const { rerender } = renderHook(({ tag }) => useWebSocket({ onEvent: (e) => vus.push(`${tag}:${e.type}`) }), {
      initialProps: { tag: "a" },
    });
    rerender({ tag: "b" });
    FausseSocket.ouvertes[0].onmessage?.({ data: JSON.stringify({ type: "x.y", payload: {} }) });
    expect(vus).toEqual(["b:x.y"]);
  });
});
