/**
 * Hermes Mobile — une réponse longue ne se perd plus (`mobile/js/jarvis.js`).
 *
 * L'incident empêché (2026-12-29, carte de 8 Go) : la première réponse dépasse la minute. Reparler affichait « HTTP 409 », et le
 * téléphone verrouillé perdait la réponse.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Jarvis } from "../../../mobile/js/jarvis.js";

const flux = (...evts: object[]) => new Response(evts.map((e) => JSON.stringify(e)).join("\n") + "\n", { headers: { "X-Hermes-Session": "conv_1" } });
const REPONSE = [{ kind: "content", text: "Voilà." }, { kind: "done" }];
let etats: string[] = [], reponses: string[] = [], appels: string[] = [];

function telephone(brut: (url: string) => Promise<Response>, json: () => Promise<unknown> = async () => ({})) {
  const aff = new Proxy({ etat: (t: string, _a?: string, c = "") => etats.push(t + c), reponse: (t: string) => reponses.push(t) }, { get: (o, k) => (o as Record<string, unknown>)[String(k)] ?? (() => {}) });
  const client = { brut: (url: string) => { appels.push(url.replace(/^.*\/conversation\//, "")); return brut(url); }, json };
  let session = "conv_1";
  const j = new Jarvis(client as never, aff as never, { session: () => session, poserSession: (s: string) => { session = s; } });
  j.voixActive = false;
  return j;
}
beforeEach(() => { etats = []; reponses = []; appels = []; });

describe("Jarvis au téléphone, réponses longues", () => {
  it("le PC finit une autre réponse : elle est annulée, et la question repart", async () => {
    let n = 0;
    const j = telephone(async (url) => (url.endsWith("/cancel") ? new Response("{}") : n++ ? flux(...REPONSE) : new Response("", { status: 409 })));
    await j.converser("quel temps fait-il");
    expect(appels).toEqual(["stream", "conv_1/cancel", "stream"]);
    expect(reponses.at(-1)).toBe("Voilà.");
    expect(etats.join()).not.toMatch(/409/);
  });

  it("la même question répétée pendant l'attente ne part pas deux fois", async () => {
    let rendre: (r: Response) => void = () => {};
    const j = telephone(() => new Promise((ok) => { rendre = ok; }));
    const premiere = j.converser("Quel temps fait-il ?");
    await vi.waitFor(() => expect(appels).toHaveLength(1));
    await j.converser("quel temps fait il");
    rendre(flux(...REPONSE));
    await premiere;
    expect(appels).toEqual(["stream"]);
  });

  it("une erreur reste à l'écran au lieu de s'effacer derrière « Prêt »", async () => {
    await telephone(async () => flux({ kind: "error", error: "modèle absent" })).converser("bonjour");
    expect(etats.at(-1)).toBe("modèle absent");
  });

  it("l'écran reste allumé pendant le travail, et se relâche au repos", async () => {
    const release = vi.fn(async () => {}), request = vi.fn(async () => ({ release, addEventListener: () => {} }));
    vi.stubGlobal("navigator", { wakeLock: { request } });
    await telephone(async () => flux(...REPONSE)).converser("bonjour");
    await vi.waitFor(() => expect(release).toHaveBeenCalledTimes(request.mock.calls.length));
    expect(request).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
