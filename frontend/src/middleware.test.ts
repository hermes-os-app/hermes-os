import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { middleware, raisonDeRefus } from "./middleware";

// §9.3 Lot C, item 11 : le proxy ajoute le jeton d'API. L'incident empêché
// est qu'il l'ajoute pour une page tierce — il deviendrait alors la porte
// que le jeton devait fermer.

const h = (entetes: Record<string, string>) => new Headers(entetes);

describe("proxy du Cockpit : qui reçoit le jeton", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("laisse passer le Cockpit lui-même", () => {
    expect(raisonDeRefus(h({ host: "127.0.0.1:3000", "sec-fetch-site": "same-origin" }))).toBeNull();
    expect(raisonDeRefus(h({ host: "localhost:3000", origin: "http://localhost:3000" }))).toBeNull();
  });

  it("laisse passer un client local sans en-tête de navigateur (curl)", () => {
    expect(raisonDeRefus(h({ host: "127.0.0.1:3000" }))).toBeNull();
  });

  it("refuse une page tierce, même en requête « simple »", () => {
    expect(raisonDeRefus(h({ host: "localhost:3000", "sec-fetch-site": "cross-site" }))).toMatch(/cross-site/);
    expect(raisonDeRefus(h({ host: "localhost:3000", origin: "https://evil.example" }))).toMatch(/origine/);
  });

  it("refuse un autre port de la même machine (same-site)", () => {
    expect(raisonDeRefus(h({ host: "localhost:3000", "sec-fetch-site": "same-site" }))).toMatch(/same-site/);
    expect(raisonDeRefus(h({ host: "localhost:3000", origin: "http://localhost:8188" }))).toMatch(/origine/);
  });

  it("refuse un rebinding DNS, que le navigateur croit même origine", () => {
    expect(
      raisonDeRefus(h({ host: "evil.example:3000", origin: "http://evil.example:3000", "sec-fetch-site": "same-origin" })),
    ).toMatch(/hôte/);
  });

  it("une page générée, isolée, ne joint que son propre aperçu", () => {
    // 2026-12-23 : la page de l'aperçu est servie sans origine. `Origin: null` ne doit ouvrir que son dossier et son app.
    const isolee = h({ host: "127.0.0.1:3000", origin: "null", "sec-fetch-site": "cross-site" });
    const base = "/api/v1/factory/travaux/a1b2/apercu";
    expect(raisonDeRefus(isolee, `${base}/site/app.js`)).toBeNull();
    expect(raisonDeRefus(isolee, `${base}/app/notes`)).toBeNull();
    for (const ailleurs of ["/api/v1/security/approvals/x/approve", base, `${base}/app/..%2f..%2f..%2fsecurity`, "/comfy/", "/api/v1/factory/travaux/a1b2/fusion"])
      expect(raisonDeRefus(isolee, ailleurs), ailleurs).not.toBeNull();
    expect(raisonDeRefus(h({ host: "evil.example" }), `${base}/site/`)).toMatch(/hôte/);
  });

  it("accepte un tunnel explicitement déclaré, et lui seul", () => {
    const tunnel = { host: "abc.trycloudflare.com", origin: "https://abc.trycloudflare.com" };
    expect(raisonDeRefus(h(tunnel))).toMatch(/hôte/);
    vi.stubEnv("HERMES_ALLOWED_HOSTS", "abc.trycloudflare.com");
    expect(raisonDeRefus(h(tunnel))).toBeNull();
  });
});

// Incident du 2026-09-30 : `/comfy` retirait `Origin` et `Sec-Fetch-Site`
// avant tout contrôle. Le garde de ComfyUI, n'ayant plus rien à comparer,
// laissait passer — le proxy relayait donc une page tierce vers ComfyUI.
describe("proxy du Cockpit : /comfy", () => {
  const requete = (entetes: Record<string, string>, chemin = "/comfy/prompt") =>
    new NextRequest(`http://localhost:3000${chemin}`, { method: "POST", headers: entetes });

  // 2026-12-11 : Pose Studio appelle ComfyUI par `/vnccs/…`. Même porte, mêmes refus, pas de jeton.
  it("tient `/vnccs` aux mêmes règles", () => {
    vi.stubEnv("HERMES_API_TOKEN", "jeton");
    expect(middleware(requete({ host: "localhost:3000", origin: "https://evil.example" }, "/vnccs/pose_library/save")).status).toBe(403);
    const r = middleware(requete({ host: "localhost:3000", origin: "http://localhost:3000" }, "/vnccs/pose_library/save"));
    expect(r.status).toBe(200);
    const relayes = (r.headers.get("x-middleware-override-headers") ?? "").split(",");
    expect(relayes).toContain("host");
    expect(relayes).not.toContain("origin");
    expect(relayes).not.toContain("x-hermes-token");
  });

  it("refuse une page tierce avant d'effacer son origine", () => {
    for (const e of <Record<string, string>[]>[
      { host: "localhost:3000", origin: "https://evil.example" },
      { host: "localhost:3000", "sec-fetch-site": "cross-site" },
      { host: "evil.example:3000", origin: "http://evil.example:3000" },
    ]) {
      expect(middleware(requete(e)).status).toBe(403);
    }
  });

  it("laisse passer le Cockpit, en-têtes retirés, sans lui donner le jeton", () => {
    vi.stubEnv("HERMES_API_TOKEN", "jeton");
    const r = middleware(
      requete({ host: "localhost:3000", origin: "http://localhost:3000", "sec-fetch-site": "same-origin" }),
    );
    expect(r.status).toBe(200);
    // La liste des en-têtes relayés : non vide, sinon l'absence ne prouve rien.
    const relayes = (r.headers.get("x-middleware-override-headers") ?? "").split(",");
    expect(relayes).toContain("host");
    for (const retire of ["origin", "sec-fetch-site", "x-hermes-token"]) {
      expect(relayes).not.toContain(retire);
    }
  });
});

// Le mode Jarvis du PC est l'application du téléphone : remplacer son jeton par celui de l'API
// faisait refuser ses commandes (403) et lui aurait donné tout le Cockpit.
describe("proxy du Cockpit : jeton d'appareil", () => {
  const requete = (autorisation: string) => new NextRequest("http://localhost:3000/api/v1/mobile/me", {
    headers: { host: "localhost:3000", authorization: autorisation } });

  it("laisse passer le jeton d'appareil, sans y ajouter le jeton d'API", () => {
    vi.stubEnv("HERMES_API_TOKEN", "secret");
    const reponse = middleware(requete("Bearer hmd_abc"));
    expect(reponse.headers.get("x-middleware-request-authorization")).toBe("Bearer hmd_abc");
    expect(reponse.headers.get("x-middleware-request-x-hermes-token")).toBeNull();
    vi.unstubAllEnvs();
  });

  it("tout autre porteur repart avec le jeton d'API", () => {
    vi.stubEnv("HERMES_API_TOKEN", "secret");
    expect(middleware(requete("Bearer autre")).headers.get("x-middleware-request-x-hermes-token")).toBe("secret");
    vi.unstubAllEnvs();
  });
});
