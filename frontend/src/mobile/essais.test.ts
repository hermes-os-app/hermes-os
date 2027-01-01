/** « Essayer ce téléphone » (audit F9) : l'avis de fin de rendu n'était vérifié que par son envoi, jamais par sa réception. */
import { afterEach, describe, expect, it, vi } from "vitest";
// eslint-disable-next-line @typescript-eslint/no-explicit-any
import * as essaisJs from "../../../mobile/js/vue-essais.js";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const E: any = essaisJs;
const poser = (i: number, plus = {}) => sessionStorage.setItem("hermes.essais", JSON.stringify({ i, resultats: {}, ...plus }));
const monter = async (json = vi.fn(async () => ({}))) => {
  const c = document.createElement("div");
  document.body.replaceChildren(c);
  await E.montrerEssais(c, { api: { json }, retour: () => document.createElement("button") });
  return { c, json };
};
const bouton = (c: HTMLElement, t: string) => [...c.querySelectorAll("button")].find((b) => b.textContent === t)!;
afterEach(() => { sessionStorage.clear(); vi.useRealTimers(); });

describe("séance d'essais du téléphone", () => {
  it("un essai par écran, et le résultat part au PC à la fin", async () => {
    const { c, json } = await monter();
    for (let i = 1; i <= 5; i++) {
      expect(c.textContent).toContain(`Essai ${i} sur 5`);
      bouton(c, "Passer").click();
      await vi.waitFor(() => expect(c.textContent).not.toContain(`Essai ${i} sur 5`));
    }
    expect(c.textContent).toContain("5 essais à revoir");
    expect(json).toHaveBeenCalledWith("/api/v1/mobile/essais", expect.objectContaining({ method: "POST" }));
  });

  it("déverrouiller l'écran redessine la page : la question sur la notification est posée, pas la consigne de départ", async () => {
    poser(3, { envoyee: true });
    const { c } = await monter();
    expect(c.textContent).toContain("est-elle arrivée écran verrouillé ?");
    bouton(c, "Oui").click();
    await vi.waitFor(() => expect(c.textContent).toContain("Essai 5 sur 5"));
  });

  it("toucher la notification valide l'essai sans rien demander", () => {
    poser(3, { envoyee: true });
    E.notificationTouchee();
    expect(E.lireSeance()).toMatchObject({ i: 4, resultats: { notification: { ok: true } } });
    E.notificationTouchee();
    expect(E.lireSeance().i).toBe(4);
  });

  it("mesure le temps sans réponse au passage du Wi-Fi à la 4G", async () => {
    let t = 0;
    const reponses = [true, false, false, true];
    const api = { json: vi.fn(async () => { t += 1000; if (!reponses.shift()) throw new Error("hors ligne"); return {}; }) };
    const r = await E.suivreLeReseau(api, () => {}, { type: () => "", pause: 0, delai: 60_000, maintenant: () => t });
    expect(r).toEqual({ ok: true, detail: "Hermes a répondu de nouveau après 2 s" });
  });
});

describe("notification touchée, application fermée", () => {
  it("l'écran annoncé se lit dans l'adresse que sw.js ouvre", async () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const { vueDuFragment } = (await import("../../../mobile/js/noyau.js")) as any;
    expect(vueDuFragment("#vue=accords")).toBe("accords");
    expect(vueDuFragment("#code=ABC")).toBe("");
  });
});
