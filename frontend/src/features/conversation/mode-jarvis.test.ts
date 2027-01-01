/** Le mode Jarvis du PC : ce PC s'apparie une fois, comme un téléphone, puis ouvre la même application. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ADRESSE_JARVIS, apparierCePC, ouvrirJarvis } from "./mode-jarvis";
import { mobileClient } from "@/services/client";

const CLE = "hermes.mobile.identifiants";
beforeEach(() => {
  const valeurs = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => valeurs.get(k) ?? null, setItem: (k: string, v: string) => void valeurs.set(k, v) });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("mode Jarvis", () => {
  it("ne redemande pas un appariement déjà fait", async () => {
    localStorage.setItem(CLE, "{}");
    const pairing = vi.spyOn(mobileClient, "pairing");
    const aller = vi.fn();
    await ouvrirJarvis(aller);
    expect(pairing).not.toHaveBeenCalled();
    expect(aller).toHaveBeenCalledWith(ADRESSE_JARVIS);
  });

  it("garde les identifiants là où l'application les relit", async () => {
    vi.spyOn(mobileClient, "pairing").mockResolvedValue({ code: "ABC" } as never);
    const envoi = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ access_token: "hmd_x" }) });
    vi.stubGlobal("fetch", envoi);
    await apparierCePC();
    expect(JSON.parse(envoi.mock.calls[0][1].body)).toEqual({ code: "ABC", name: "Ce PC" });
    expect(localStorage.getItem(CLE)).toContain("hmd_x");
  });

  it("n'ouvre rien si l'appariement échoue", async () => {
    vi.spyOn(mobileClient, "pairing").mockRejectedValue(new Error("porte fermée"));
    const aller = vi.fn();
    await expect(ouvrirJarvis(aller)).rejects.toThrow("porte fermée");
    expect(aller).not.toHaveBeenCalled();
  });
});
