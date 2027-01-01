/** L'application Android ne prévenait jamais qu'une version plus récente l'attendait (2026-12-27). */
import { beforeEach, expect, it, vi } from "vitest";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
import * as versionJs from "../../../mobile/js/version.js";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const V: any = versionJs;
const lire = (f: unknown, ok = true) => vi.fn(async () => ({ ok, json: async () => f }));
beforeEach(() => document.body.replaceChildren());

it("prévient l'application en retard, et elle seule", async () => {
  const f = { version: 5, nom: "1.4" };
  expect(await V.avertir({ version: () => 5 }, lire(f))).toBeNull();
  expect(await V.avertir(null, lire(f))).toBeNull();
  expect(await V.avertir({ version: () => 4 }, lire(f, false))).toBeNull();
  expect(await V.avertir({ version: () => 4 }, vi.fn(async () => { throw new Error("éteint"); }))).toBeNull();
  const pont = { version: () => 4, mettreAJour: vi.fn() };
  const avis = await V.avertir(pont, lire(f));
  expect(avis.textContent).toContain("1.4");
  avis.querySelector("button.principal").click();
  expect(pont.mettreAJour).toHaveBeenCalledOnce();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  (window as any).hermesMaj("Téléchargement : 40 %");
  expect(avis.textContent).toContain("40 %");
  expect(await V.avertir(pont, lire(f))).toBeNull();
});

it("envoie une application d'avant la 1.4 vers le navigateur", async () => {
  const pont = { ouvrirExterne: vi.fn() };
  const avis = await V.avertir(pont, lire({ version: 5, nom: "1.4" }));
  avis.querySelector("button.principal").click();
  expect(pont.ouvrirExterne.mock.calls[0]![0]).toMatch(/\/mobile\/jarvis\.apk\?v=5$/);
});
