/**
 * Hermes Mobile — la conversation parlée survit à une coupure du réseau (`mobile/js/direct.js`).
 *
 * L'incident empêché (2026-12-27) : passer du Wi-Fi à la 4G fermait le micro sur « Micro fermé », et rien ne le rouvrait.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConversationDirecte, REPRISE_MS } from "../../../mobile/js/direct.js";

class Prise {
  static OPEN = 1;
  static toutes: Prise[] = [];
  static refuse = false;
  readyState = 0;
  envoyes: unknown[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((m: { data: unknown }) => void) | null = null;
  constructor(public url: string) {
    Prise.toutes.push(this);
    queueMicrotask(() => {
      if (Prise.refuse) return this.onclose?.();
      this.readyState = 1;
      this.onopen?.();
    });
  }
  send(x: unknown) { this.envoyes.push(x); }
  close() { this.readyState = 3; this.onclose?.(); }
}

const evenements: { type: string }[] = [];
const surFermeture = vi.fn();
const trame = () => new ArrayBuffer(1024);

async function ouverte() {
  const d = new ConversationDirecte({ jeton: async () => "j", voix: "male", session: () => "conv_1",
    surEvenement: (e: { type: string }) => evenements.push(e), surFermeture });
  await d.brancher(false);
  return d;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", Prise);
  Prise.toutes = [];
  Prise.refuse = false;
  evenements.length = 0;
  surFermeture.mockClear();
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("ConversationDirecte", () => {
  it("rebranche seule, dans la même conversation, sans refaire le point", async () => {
    const d = await ouverte();
    Prise.toutes[0].close();
    expect(evenements.map((e) => e.type)).toEqual(["reconnexion"]);
    await vi.advanceTimersByTimeAsync(250);
    expect(Prise.toutes).toHaveLength(2);
    expect(Prise.toutes[1].url).toContain("session=conv_1");
    expect(Prise.toutes[1].url).toContain("reprise=1");
    expect(d.ws).toBe(Prise.toutes[1]);
    expect(surFermeture).not.toHaveBeenCalled();
  });

  it("garde ce qui se dit pendant la coupure, et l'envoie au retour", async () => {
    const d = await ouverte();
    Prise.toutes[0].close();
    d.monter(trame());
    d.monter(trame());
    await vi.advanceTimersByTimeAsync(250);
    expect(Prise.toutes[1].envoyes).toHaveLength(2);
  });

  it("ne garde pas plus de douze secondes de parole", async () => {
    const d = await ouverte();
    Prise.refuse = true;
    Prise.toutes[0].close();
    for (let i = 0; i < 2000; i++) d.monter(trame());
    expect(d.attente.length).toBe(375);
  });

  it("un lien muet est tenu pour mort", async () => {
    const d = await ouverte();
    d.sonder();
    expect(Prise.toutes[0].envoyes).toEqual(['{"type":"ping"}']);
    await vi.advanceTimersByTimeAsync(6100);
    d.sonder();
    await vi.advanceTimersByTimeAsync(250);
    expect(Prise.toutes).toHaveLength(2);
  });

  it("un lien qui répond reste en place, et la réponse n'arrive pas à l'écran", async () => {
    const d = await ouverte();
    d.sonder();
    Prise.toutes[0].onmessage?.({ data: '{"type":"pong"}' });
    await vi.advanceTimersByTimeAsync(7000);
    d.sonder();
    expect(Prise.toutes).toHaveLength(1);
    expect(evenements).toEqual([]);
  });

  it("abandonne après le délai, et le dit", async () => {
    await ouverte();
    Prise.refuse = true;
    Prise.toutes[0].close();
    await vi.advanceTimersByTimeAsync(REPRISE_MS + 6000);
    expect(surFermeture).toHaveBeenCalledTimes(1);
  });

  it("fermée par l'opérateur, elle ne se rouvre pas", async () => {
    const d = await ouverte();
    d.fermer();
    await vi.advanceTimersByTimeAsync(REPRISE_MS);
    expect(Prise.toutes).toHaveLength(1);
  });
});
