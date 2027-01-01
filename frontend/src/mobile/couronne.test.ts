/** Les boutons de l'écran de voix (2026-12-31) : un seul compte, un micro qui dit ce qu'il fera, des icônes qui restent si la toile manque. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("../../../mobile/js/figure.js", () => ({ figure: () => new Proxy({}, { get: () => () => {} }) }));
import * as vueJs from "../../../mobile/js/vue-jarvis.js";
import { couronne, rvb } from "../../../mobile/js/couronne.js";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const V: any = vueJs;
const ligne = (vue: string, urgence = "maintenant") => ({ id: vue, vue, urgence });
let vivant: { liberer(): void } | null = null;

const monter = async (lignes: object[], compte: number, voix: object = {}) => {
  document.body.replaceChildren();
  const json = vi.fn(async (u: string) => {
    if (u.endsWith("/mobile/attente")) return { lignes, illisibles: [], partiel: false, compte };
    if (u.endsWith("/voice/state")) return voix;
    throw new Error("absent");
  });
  const ouvrirCockpit = vi.fn();
  vivant = V.montrerJarvis(document.body, { api: { json, jeton: async () => "x" }, portees: ["chat", "approvals"], ouvrirCockpit,
    memoire: { session: () => "", poserSession: () => {} }, signaler: vi.fn(), essayer: vi.fn(), oublier: vi.fn() });
  await vi.waitFor(() => expect(json).toHaveBeenCalledWith("/api/v1/mobile/attente"));
  await new Promise((r) => setTimeout(r, 0));
  return { ouvrirCockpit, bouton: (nom: string) => [...document.querySelectorAll<HTMLButtonElement>(".j-braise")].find((b) => b.textContent === nom)! };
};
beforeEach(() => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem() {}, removeItem() {} });
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  HTMLCanvasElement.prototype.getContext = (() => null) as never;
});
afterEach(() => { vivant?.liberer(); vivant = null; vi.unstubAllGlobals(); });

describe("les boutons de l'écran de voix", () => {
  it("un seul compte, en toutes lettres, qui ouvre l'écran où tout ce qu'il compte se voit", async () => {
    let e = await monter([ligne("governance"), ligne("governance"), ligne("system", "plus_tard")], 2);
    expect(document.querySelectorAll(".alerte")).toHaveLength(1);
    e.bouton("2 à décider").click();
    expect(e.ouvrirCockpit).toHaveBeenLastCalledWith("governance");
    vivant?.liberer();
    e = await monter([ligne("governance"), ligne("execution")], 2);
    e.bouton("2 à décider").click();
    expect(e.ouvrirCockpit).toHaveBeenLastCalledWith("dashboard");
  });

  it("rien n'attend : le bouclier dit « Garde » et ne chauffe pas", async () => {
    const e = await monter([], 0);
    e.bouton("Garde").click();
    expect(e.ouvrirCockpit).toHaveBeenCalledWith("governance");
    expect(document.querySelector(".alerte")).toBeNull();
  });

  it("« Nouveau » est dans l'arc, « Options » en haut, et le micro au centre", async () => {
    await monter([], 0);
    const noms = (s: string) => [...document.querySelectorAll(`${s} .j-braise`)].map((b) => b.textContent);
    expect(noms(".j-rangee")).toEqual(["Nouveau", "Image", "Parler", "Écrire", "Historique"]);
    expect(noms(".j-tete")).toEqual(["Options", "Garde", "Hermes OS"]);
  });

  it("sans toile, les icônes au trait restent visibles", () => {
    const ecran = document.createElement("div");
    couronne(ecran).detruire();
    expect(ecran.classList.contains("braises")).toBe(false);
  });

  it("lit les deux écritures d'une couleur du thème", () => {
    expect(rvb("rgb(230, 142, 13)")).toEqual([230, 142, 13]);
    expect(rvb("color(srgb 1 0.5 0)")).toEqual([255, 127.5, 0]);
  });
});
