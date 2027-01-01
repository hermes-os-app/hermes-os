/**
 * Hermes Mobile — le noyau du client (`mobile/js/noyau.js`, §9.3b).
 *
 * Les incidents empêchés :
 * - deux requêtes qui expirent ensemble présentent deux fois le même jeton
 *   de rafraîchissement ; le serveur y voit une copie et révoque le
 *   téléphone de l'opérateur ;
 * - une ligne NDJSON coupée par la 4G perdue, donc un bout de réponse ;
 * - une reconnexion qui rejoue des événements au lieu de relire l'état.
 */
import { describe, expect, it, vi } from "vitest";
import * as noyauJs from "../../../mobile/js/noyau.js";

// Le module est typé par JSDoc et vérifié par `tsc -p mobile/jsconfig.json` ;
// ici, les doublures (fetch, WebSocket) ne sont pas des implémentations
// complètes, et c'est voulu.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const noyau: any = noyauJs;

function stockage() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  };
}

function reponse(statut: number, corps: unknown) {
  return new Response(JSON.stringify(corps), { status: statut,
    headers: { "Content-Type": "application/json" } });
}

const IDENT = { device_id: "d", access_token: "hmd_a", refresh_token: "hmr_1", scopes: ["chat"],
  access_expires_at: 1000 };

describe("client", () => {
  it("un seul rafraîchissement pour des requêtes simultanées", async () => {
    const mag = noyau.magasin(stockage());
    mag.poser({ ...IDENT, access_expires_at: 0 });
    let rafraichissements = 0;
    const f = vi.fn(async (url: string) => {
      if (url.endsWith("/mobile/auth")) {
        rafraichissements += 1;
        await new Promise((r) => setTimeout(r, 5));
        return reponse(200, { ...IDENT, access_token: "hmd_b", refresh_token: "hmr_2",
          access_expires_at: 99999 });
      }
      return reponse(200, { ok: true });
    });
    const c = noyau.client({ fetch: f, magasin: mag, maintenant: () => 500 });
    await Promise.all([c.json("/a"), c.json("/b"), c.json("/c")]);
    expect(rafraichissements).toBe(1);
    expect(mag.identifiants().refresh_token).toBe("hmr_2");
  });

  it("un 401 au rafraîchissement oublie l'appareil", async () => {
    const mag = noyau.magasin(stockage());
    mag.poser({ ...IDENT, access_expires_at: 0 });
    const surRevocation = vi.fn();
    const f = vi.fn(async () => reponse(401, { detail: "appareil révoqué" }));
    const c = noyau.client({ fetch: f, magasin: mag, maintenant: () => 500, surRevocation });
    await expect(c.json("/a")).rejects.toThrow("appareil révoqué");
    expect(mag.identifiants()).toBeNull();
    expect(surRevocation).toHaveBeenCalledOnce();
  });

  it("un 401 en vol déclenche un rafraîchissement et une seule nouvelle tentative", async () => {
    const mag = noyau.magasin(stockage());
    mag.poser(IDENT);
    const appels: string[] = [];
    const f = vi.fn(async (url: string, init?: RequestInit) => {
      const auth = new Headers(init?.headers).get("Authorization") ?? "";
      appels.push(`${url} ${auth}`);
      if (url.endsWith("/mobile/auth")) return reponse(200, { ...IDENT, access_token: "hmd_b" });
      return auth === "Bearer hmd_b" ? reponse(200, { ok: 1 }) : reponse(401, {});
    });
    const c = noyau.client({ fetch: f, magasin: mag, maintenant: () => 0 });
    expect(await c.json("/x")).toEqual({ ok: 1 });
    expect(appels).toEqual(["/x Bearer hmd_a", "/api/v1/mobile/auth ", "/x Bearer hmd_b"]);
  });

  it("le jeton part en en-tête, jamais dans l'URL", async () => {
    const mag = noyau.magasin(stockage());
    mag.poser(IDENT);
    const f = vi.fn(async () => reponse(200, {}));
    await noyau.client({ fetch: f, magasin: mag, maintenant: () => 0 }).json("/api/v1/missions");
    const [url] = f.mock.calls[0] as unknown as [string];
    expect(url).not.toContain("hmd_");
  });
});

describe("lecteurNdjson", () => {
  it("recolle une ligne coupée entre deux morceaux", () => {
    const l = noyau.lecteurNdjson();
    expect(l.pousser('{"kind":"content","text":"Bon')).toEqual([]);
    expect(l.pousser('jour"}\n{"kind":"done"}')).toEqual([{ kind: "content", text: "Bonjour" }]);
    expect(l.finir()).toEqual([{ kind: "done" }]);
  });

  it("ignore une ligne illisible sans perdre la suivante", () => {
    const l = noyau.lecteurNdjson();
    expect(l.pousser('pas du json\n{"kind":"content","text":"x"}\n')).toEqual(
      [{ kind: "content", text: "x" }]);
  });
});

describe("reconnexion", () => {
  it("le délai croît puis plafonne à 30 s (± 25 %)", () => {
    expect(noyau.delaiReconnexion(0, () => 0.5)).toBe(500);
    expect(noyau.delaiReconnexion(3, () => 0.5)).toBe(4000);
    expect(noyau.delaiReconnexion(50, () => 1)).toBe(37500);
    expect(noyau.delaiReconnexion(50, () => 0)).toBe(22500);
  });

  it("chaque (re)connexion relit l'état, et le jeton voyage en sous-protocole", async () => {
    const sockets: FakeWs[] = [];
    class FakeWs {
      readyState = 0;
      onopen: (() => void) | null = null;
      onclose: (() => void) | null = null;
      onmessage: ((m: { data: string }) => void) | null = null;
      constructor(public url: string, public protocoles: string[]) { sockets.push(this); }
      close() { this.onclose?.(); }
    }
    const minuteurs: (() => void)[] = [];
    const surConnexion = vi.fn();
    const evenements: unknown[] = [];
    const flux = noyau.fluxEvenements({
      url: "wss://h/api/v1/ws", jeton: async () => "hmd_z",
      surEvenement: (e: unknown) => evenements.push(e), surConnexion,
      WebSocket: FakeWs, minuteur: (fn: () => void) => { minuteurs.push(fn); return 0; },
    });
    await Promise.resolve();
    expect(sockets[0].url).toBe("wss://h/api/v1/ws");
    expect(sockets[0].protocoles).toEqual(["hermes", "bearer.hmd_z"]);
    sockets[0].onopen?.();
    sockets[0].onmessage?.({ data: '{"type":"mission.started"}' });
    sockets[0].close();
    expect(minuteurs).toHaveLength(1);
    minuteurs[0]();
    await Promise.resolve();
    await Promise.resolve();
    sockets[1].onopen?.();
    expect(surConnexion).toHaveBeenCalledTimes(2);
    expect(evenements).toEqual([{ type: "mission.started" }]);
    flux.fermer();
  });
});

describe("codeDuFragment", () => {
  it("lit le code du lien du QR", () => {
    expect(noyau.codeDuFragment("#pair=abcd2345")).toBe("ABCD2345");
    expect(noyau.codeDuFragment("#autre=1")).toBe("");
  });
});
