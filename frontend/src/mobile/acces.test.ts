/** Sans l'accès complet, le téléphone montrait une console périmée ; il dit maintenant quoi faire, et s'ouvre seul (2026-12-31). */
import { afterEach, describe, expect, it, vi } from "vitest";
import * as accesJs from "../../../mobile/js/vue-acces.js";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const A: any = accesJs;
afterEach(() => vi.useRealTimers());

const monter = async (portees: string[][]) => {
  vi.useFakeTimers();
  const c = document.createElement("div");
  document.body.replaceChildren(c);
  const json = vi.fn(async (u: string) => u.endsWith("/me") ? { device: { portees: portees.length > 1 ? portees.shift() : portees[0] } }
    : { lignes: [], illisibles: [], partiel: true, compte: 0 });
  const accorde = vi.fn();
  const ctx = { api: { json }, retour: () => document.createElement("button"), signaler: vi.fn(), accords: true, redessiner: vi.fn(),
    vivant: () => c.isConnected, accorde };
  await A.montrerAcces(c, ctx, 100);
  return { c, json, accorde, ctx };
};

describe("téléphone sans accès complet", () => {
  it("dit où le donner, puis s'ouvre dès que le PC l'a donné", async () => {
    const { c, accorde } = await monter([["chat"], ["chat", "complet"]]);
    expect(c.textContent).toContain("Donner l'accès complet");
    await vi.advanceTimersByTimeAsync(100);
    expect(accorde).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(100);
    expect(accorde).toHaveBeenCalledWith(["chat", "complet"]);
  });

  it("redessiné, il ne se répète pas et ne guette qu'une fois ; quitté, il se tait", async () => {
    const { c, json, ctx } = await monter([["chat"]]);
    await A.montrerAcces(c, ctx, 100);
    expect(c.querySelectorAll("ol")).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(100);
    const demandes = () => json.mock.calls.filter(([u]) => u.endsWith("/me")).length;
    expect(demandes()).toBe(1);
    c.remove();
    await vi.advanceTimersByTimeAsync(500);
    expect(demandes()).toBe(1);
  });
});
