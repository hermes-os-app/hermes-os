/** Le téléphone d'un proche : une page, trois gestes, et une saisie qu'une relecture n'efface pas. */
import { afterEach, expect, it, vi } from "vitest";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
import * as foyerJs from "../../../mobile/js/vue-foyer.js";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const F: any = foyerJs;
const auj = F.jourLocal();
const d = { semaine: "s", precedente: "a", suivante: "b", rayons: [{ nom: "Frais", articles: [{ id: "a1", texte: "Lait", quantite: "2", fait: false }] }],
  jours: [{ date: auj, nom: "Lundi", anniversaires: [], repas: null, evenements: [{ id: "e", titre: "Piscine", debut: Date.now() / 1000, entier: true }] }] };
afterEach(() => vi.useRealTimers());

it("coche, ajoute, et garde ce qu'on écrit pendant une relecture", async () => {
  vi.useFakeTimers({ toFake: ["setInterval"] });
  const json = vi.fn(async (url: string) => (url.endsWith("/foyer") ? structuredClone(d) : {}));
  const c = document.createElement("div");
  document.body.replaceChildren(c);
  await F.montrerFoyer(c, { api: { json }, nom: "Tablette", signaler: vi.fn() });
  expect(c.textContent).toContain("Journée · Piscine");
  (c.querySelector("input[type=checkbox]") as HTMLInputElement).click();
  await vi.waitFor(() => expect(json).toHaveBeenCalledWith("/api/v1/quotidien/articles/a1", { method: "PUT", json: { fait: true } }));
  await vi.waitFor(() => expect(json.mock.calls.filter(([u]) => u.endsWith("/foyer")).length).toBe(2));
  const champ = c.querySelector("[aria-label='À acheter']") as HTMLInputElement;
  champ.focus();
  champ.value = "poi";
  vi.advanceTimersByTime(31_000);
  await Promise.resolve();
  expect((c.querySelector("[aria-label='À acheter']") as HTMLInputElement).value).toBe("poi");
});

it("un ordinateur éteint se dit, avec de quoi réessayer", async () => {
  vi.useFakeTimers({ toFake: ["setInterval"] });
  const c = document.createElement("div");
  await F.montrerFoyer(c, { api: { json: vi.fn(async () => { throw new Error("x"); }) }, nom: "", signaler: vi.fn() });
  expect(c.querySelector("[role=alert]")?.textContent).toContain("éteint");
  expect(c.textContent).toContain("Réessayer");
});
