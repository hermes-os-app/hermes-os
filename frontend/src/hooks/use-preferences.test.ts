import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Cet environnement de test n'a pas de `localStorage` : ses clés doivent s'énumérer comme les vraies. */
function memoire(): Storage {
  const m = Object.create({
    getItem(this: Record<string, string>, c: string) { return Object.hasOwn(this, c) ? this[c] : null; },
    setItem(this: Record<string, string>, c: string, v: string) { this[c] = String(v); },
    clear(this: Record<string, string>) { for (const c of Object.keys(this)) delete this[c]; },
  });
  return m as Storage;
}

/** Le fichier relu à neuf, comme à l'ouverture de la page. */
async function ouvrir(langueDuNavigateur: string) {
  vi.resetModules();
  vi.spyOn(window.navigator, "language", "get").mockReturnValue(langueDuNavigateur);
  const m = await import("@/hooks/use-preferences");
  // Un écran enregistre son propre réglage avant que les préférences ne soient lues.
  window.localStorage.setItem("hermes.rail.replie", "non");
  m.usePreferences.getState().charger();
  return m.usePreferences.getState();
}

describe("langue à la première ouverture", () => {
  beforeEach(() => vi.stubGlobal("localStorage", memoire()));
  afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("un navigateur en anglais ouvre en anglais, et le reste ensuite", async () => {
    // Linux neuf, 2026-12-31 : un anglophone ouvrait une interface en français.
    expect((await ouvrir("en-US")).langue).toBe("en");
    expect((await ouvrir("en-US")).langue).toBe("en");
  });

  it("un navigateur en français ouvre en français, une autre langue en anglais", async () => {
    expect((await ouvrir("fr-CA")).langue).toBe("fr");
    window.localStorage.clear();
    expect((await ouvrir("de-DE")).langue).toBe("en");
  });

  it("un Hermes OS déjà employé ne change pas de langue à la mise à jour", async () => {
    window.localStorage.setItem("hermes.decouverte", "vue");
    expect((await ouvrir("en-US")).langue).toBe("fr");
  });

  it("le choix enregistré l'emporte sur le navigateur", async () => {
    window.localStorage.setItem("hermes.preferences", JSON.stringify({ langue: "fr" }));
    expect((await ouvrir("en-US")).langue).toBe("fr");
  });
});
