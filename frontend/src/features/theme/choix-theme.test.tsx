import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { OmarchyThemeBridge } from "./omarchy-theme-bridge";
import { CLE_THEME, choisirTheme, lireChoixTheme } from "./choix-theme";

/** Choix Braise / Omarchy (2026-10-16), lu par le pont de thème. Avant : la palette Omarchy
 *  s'appliquait d'office dès qu'elle était lisible ; Braise n'était qu'un
 *  repli, impossible à choisir. */

// jsdom n'expose pas `localStorage` ici (même contournement que
// dashboard-view.navigation.test.tsx) : un stockage en mémoire.
const memoire = new Map<string, string>();
const stockage = {
  getItem: (k: string): string | null => memoire.get(k) ?? null,
  setItem: (k: string, v: string) => void memoire.set(k, v),
  removeItem: (k: string) => void memoire.delete(k),
  clear: () => memoire.clear(),
};
Object.defineProperty(window, "localStorage", { configurable: true, value: stockage });

const PALETTE = {
  theme: "osaka-jade", mode: "dark", source: "/x", available: true, reason: "",
  colors: { background: "#111c18", foreground: "#c1c497", accent: "#509475", red: "#ff5345",
    yellow: "#459451", green: "#549e6a", blue: "#509475", cyan: "#2dd5b7", magenta: "#d2689c",
    muted: "#23372b", selection_background: "#23372b" },
};

let appels = 0;
function monter() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <OmarchyThemeBridge />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  appels = 0;
  window.localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async () => {
    appels += 1;
    return new Response(JSON.stringify(PALETTE), { status: 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  const root = document.documentElement;
  root.removeAttribute("style");
  root.className = "";
  delete root.dataset.themeHermes;
  delete root.dataset.omarchyTheme;
  delete root.dataset.omarchyMode;
});

const racine = () => document.documentElement;

describe("choix du thème", () => {
  it("par défaut, l'interface suit Omarchy comme avant", async () => {
    monter();
    await waitFor(() => expect(racine().classList.contains("omarchy-theme-ready")).toBe(true));
    expect(racine().style.getPropertyValue("--hermes-sodium")).not.toBe("");
    expect(racine().dataset.themeHermes).toBe("omarchy");
  });

  it("après un redémarrage, Braise reste et la palette Omarchy n'est même pas lue", async () => {
    window.localStorage.setItem(CLE_THEME, "braise");
    monter();
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(appels).toBe(0);
    expect(racine().classList.contains("omarchy-theme-ready")).toBe(false);
    expect(racine().dataset.themeHermes).toBe("braise");
  });

  it("une valeur stockée inconnue ou un stockage refusé retombe sur le défaut", () => {
    window.localStorage.setItem(CLE_THEME, "rose");
    expect(lireChoixTheme()).toBe("omarchy");
    const avant = stockage.getItem;
    stockage.getItem = () => { throw new Error("refusé"); };
    expect(lireChoixTheme()).toBe("omarchy");
    stockage.getItem = avant;
  });

  it("un autre onglet qui change le thème est suivi", async () => {
    monter();
    await waitFor(() => expect(racine().classList.contains("omarchy-theme-ready")).toBe(true));
    act(() => {
      window.localStorage.setItem(CLE_THEME, "braise");
      window.dispatchEvent(new StorageEvent("storage", { key: CLE_THEME, newValue: "braise" }));
    });
    await waitFor(() => expect(racine().dataset.themeHermes).toBe("braise"));
    expect(racine().classList.contains("omarchy-theme-ready")).toBe(false);
    act(() => choisirTheme("omarchy"));
    await waitFor(() => expect(racine().classList.contains("omarchy-theme-ready")).toBe(true));
  });
});
