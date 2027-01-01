/**
 * Neural Core en direct (2026-11-13) : avant, un nœud créé pendant que la vue
 * était ouverte n'apparaissait qu'au rechargement de la page. Une rafale
 * d'annonces ne doit pas pour autant déclencher une relecture par annonce.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

let events: { type: string; timestamp: string }[] = [];
vi.mock("@/hooks/use-store", () => ({
  useCockpitStore: (sel: (s: unknown) => unknown) => sel({ liveEvents: events }),
}));

import { DELAI_RELECTURE_MS, dernierChangement, useGrapheVivant } from "./graphe-vivant";

const annonce = (iso: string) => ({ type: "graph.updated", timestamp: iso });
afterEach(() => { vi.useRealTimers(); events = []; });

describe("graphe vivant", () => {
  it("ne retient que les annonces du graphe", () => {
    expect(dernierChangement([
      annonce("2026-11-13T10:00:00Z"), { type: "mission.created", timestamp: "2026-11-13T11:00:00Z" },
    ] as never)).toBe(Date.parse("2026-11-13T10:00:00Z"));
  });

  it("ignore ce qui précède l'ouverture de la vue", () => {
    vi.useFakeTimers();
    events = [annonce("2026-11-13T10:00:00Z")];
    const relire = vi.fn();
    renderHook(() => useGrapheVivant(relire));
    act(() => { vi.advanceTimersByTime(DELAI_RELECTURE_MS * 2); });
    expect(relire).not.toHaveBeenCalled();
  });

  it("relit une seule fois pour une rafale, sans repousser la relecture", () => {
    vi.useFakeTimers();
    const relire = vi.fn();
    const { rerender } = renderHook(() => useGrapheVivant(relire));
    for (let i = 0; i < 5; i++) {
      events = [...events, annonce(`2026-11-13T10:00:0${i}Z`)];
      rerender();
      act(() => { vi.advanceTimersByTime(DELAI_RELECTURE_MS / 4); });
    }
    // 5 annonces étalées sur 1,25 délai : une relecture au bout du premier délai.
    expect(relire).toHaveBeenCalledTimes(1);
    act(() => { vi.advanceTimersByTime(DELAI_RELECTURE_MS); });
    expect(relire).toHaveBeenCalledTimes(2); // la fin de rafale est rattrapée
  });
});
