// @ts-check
/**
 * Un téléphone qui n'a pas encore l'accès complet : dire comment le donner, et trancher ce qui attend en attendant.
 *
 * L'accès se donne au PC, jamais d'ici (`backend/mobile/routes.py`, « jamais depuis le téléphone »). L'écran guette la réponse
 * et ouvre Hermes OS dès qu'elle arrive : personne n'a à revenir toucher un bouton.
 */
import { V1 } from "./noyau.js";
import { h } from "./rendu.js";
import { montrerAccords } from "./vue-accords.js";

/**
 * @param {HTMLElement} c
 * @param {{ api: { json(c: string, o?: any): Promise<any> }, retour(): HTMLElement, signaler(t: string): void, accords: boolean,
 *   redessiner(): void, vivant(): boolean, accorde(portees: string[]): void }} ctx
 */
export async function montrerAcces(c, ctx, pause = 3000) {
  if (!c.dataset.guette) {
    c.dataset.guette = "1";
    const guetter = async () => {
      if (!ctx.vivant()) return;
      const moi = await ctx.api.json(`${V1}/mobile/me`).catch(() => null);
      if (!ctx.vivant()) return;
      if (moi?.device?.portees?.includes("complet")) return ctx.accorde(moi.device.portees);
      setTimeout(guetter, pause);
    };
    setTimeout(guetter, pause);
  }
  const demandes = c.querySelector("section") ?? h("section", {});
  if (!c.firstChild) {
    c.append(h("main", { class: "acces" }, ctx.retour(), h("h1", {}, "Ouvrir Hermes OS ici"),
      h("p", { class: "doux" }, "Ton PC doit d'abord donner l'accès complet à ce téléphone. C'est à faire une seule fois."),
      h("ol", {}, h("li", {}, "Sur le PC, ouvre Hermes OS, puis « Garde »."), h("li", {}, "Ouvre « Clés, accès et téléphones »."),
        h("li", {}, "À côté de ce téléphone, clique sur « Donner l'accès complet ».")),
      h("p", { class: "doux", role: "status" }, "Cet écran s'ouvrira tout seul dès que ce sera fait.")), demandes);
  }
  if (ctx.accords) {
    await montrerAccords(/** @type {HTMLElement} */ (demandes), { api: /** @type {any} */ (ctx.api), complet: false, signaler: ctx.signaler, surCompte: () => {},
      ouvrirCockpit: () => {}, rafraichir: ctx.redessiner });
    // « Rien ne t'attend » n'apprend rien sous un mode d'emploi ; une lecture ratée, elle, se dit.
    demandes.toggleAttribute("hidden", !demandes.querySelector(".demande, .erreur"));
  }
}
