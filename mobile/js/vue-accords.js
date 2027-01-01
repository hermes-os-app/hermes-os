// @ts-check
/**
 * Tout ce qui t'attend, trié par urgence (audit E4, 2026-12-23).
 *
 * L'écran ne montrait que les demandes d'Aegis et disait « aucune » pendant que l'Atelier en comptait dix-huit. Le serveur
 * compose la liste (`backend/mobile/attente.py`) : la même règle pour tous les écrans. Seule une demande d'Aegis se tranche
 * ici, d'un geste, par la commande existante ; le reste s'ouvre dans Hermes OS, au bon écran.
 */
import { ErreurHermes, V1 } from "./noyau.js";
import { pluriel } from "./noms.js";
import { h, ilYA } from "./rendu.js";

/** @typedef {{ id: string, cible: string, source: string, urgence: string, titre: string, detail: string,
 *   depuis: number | null, vue: string, onglet: string, decision: boolean }} Ligne */
/** @typedef {{ lignes: Ligne[], illisibles: string[], partiel: boolean, compte: number }} Attente */

const SOURCES = /** @type {Record<string, string>} */ ({
  aegis: "Aegis", atelier: "Atelier", arsenal: "Arsenal", memoire: "Mémoire", maj: "Mises à jour",
  panne: "Hermes OS" });
const SECTIONS = /** @type {const} */ ([
  ["maintenant", "Maintenant", "Quelque chose est arrêté tant que tu n'as pas répondu."],
  ["bientot", "À décider", "Rien ne tourne en attendant, mais le travail n'avancera pas seul."],
  ["plus_tard", "Quand tu veux", ""],
]);
/** La liste vient de bouger : un doigt déjà parti toucherait la demande suivante. */
const GARDE_MS = 500;

/** @param {ReturnType<import("./noyau.js").client>} api @returns {Promise<Attente>} */
export async function releverAttente(api) {
  try {
    return await api.json(`${V1}/mobile/attente`);
  } catch (e) {
    // Un serveur pas encore redémarré ne connaît pas la liste : les demandes d'Aegis, elles, ne doivent jamais se perdre.
    if (!(e instanceof ErreurHermes) || (e.statut !== 403 && e.statut !== 404)) throw e;
    const demandes = await api.json(`${V1}/security/approvals?status=pending`);
    const lignes = demandes.map((/** @type {any} */ a) => ({ id: `aegis:${a.id}`, cible: a.id, source: "aegis",
      urgence: "maintenant", titre: String(a.description || a.action_type), decision: true, vue: "governance", onglet: "",
      detail: [a.target_path, a.reason].filter(Boolean).join(" · "), depuis: Date.parse(a.created_at) / 1000 || null }));
    return { lignes, illisibles: [], partiel: true, compte: lignes.length };
  }
}

/**
 * @param {HTMLElement} c
 * @param {{ api: ReturnType<import("./noyau.js").client>, complet: boolean, signaler(t: string): void,
 *   ouvrirCockpit(vue: string, onglet: string): void, surCompte(n: number): void, rafraichir(): void }} ctx
 */
export async function montrerAccords(c, ctx) {
  const { api } = ctx;
  const attente = await releverAttente(api);
  ctx.surCompte(attente.compte);
  const signature = attente.lignes.map((l) => l.id).join("|");
  const bouge = c.dataset.signature !== undefined && c.dataset.signature !== signature;
  c.dataset.signature = signature;
  const depuis = performance.now();

  /** @param {Ligne} l @param {boolean} accorder @param {HTMLElement} carte */
  const decider = async (l, accorder, carte) => {
    if (bouge && performance.now() - depuis < GARDE_MS) return;
    carte.querySelectorAll("button").forEach((b) => b.setAttribute("disabled", ""));
    try {
      const p = await api.json(`${V1}/mobile/commands/interpret`, { method: "POST",
        json: { command: accorder ? "approval.accept" : "approval.reject", arguments: { approval_id: l.cible } } });
      if (!p.proposition) throw new Error(p.message);
      const r = await api.json(`${V1}/mobile/commands/execute`, { method: "POST", json: { proposition_id: p.proposition.id } });
      ctx.signaler(r.message);
    } catch (e) {
      ctx.signaler(e instanceof Error ? e.message : String(e));
    }
    ctx.rafraichir();
  };

  /** @param {Ligne} l */
  const carteDe = (l) => {
    const carte = h("article", { class: `demande ${l.urgence}`, "aria-label": l.titre },
      h("p", { class: "demande-source" }, SOURCES[l.source] ?? l.source, l.depuis ? ` · ${ilYA(l.depuis)}` : ""),
      h("h3", {}, l.titre),
      l.detail ? h("p", { class: "doux" }, l.detail) : null);
    if (l.decision) {
      carte.append(h("div", { class: "rang decision" },
        h("button", { class: "principal", onclick: () => decider(l, true, carte) }, "Accorder une fois"),
        h("button", { class: "danger", onclick: () => decider(l, false, carte) }, "Refuser")));
    } else if (ctx.complet) {
      carte.append(h("button", { class: "ouvrir", onclick: () => ctx.ouvrirCockpit(l.vue, l.onglet) },
        l.urgence === "plus_tard" ? "Voir" : "Voir et décider"));
    }
    return carte;
  };

  const total = attente.compte;
  c.replaceChildren(h("main", {},
    h("h1", {}, total ? pluriel(total, "décision t'attend", "décisions t'attendent") : "Rien ne t'attend"),
    ...attente.illisibles.map((s) => h("p", { class: "erreur", role: "alert" }, `${s} : lecture impossible, la liste est incomplète.`)),
    ...SECTIONS.flatMap(([cle, titre, dit]) => {
      const lignes = attente.lignes.filter((l) => l.urgence === cle);
      if (!lignes.length) return [];
      return [h("section", { class: "demandes", "aria-label": titre }, h("h2", {}, titre), dit ? h("p", { class: "doux" }, dit) : null,
        ...lignes.map(carteDe))];
    }),
    h("p", { class: "doux pied" }, attente.partiel
      ? "Cet appareil ne voit que les demandes d'Aegis. Pour le reste, donne-lui l'accès complet sur le PC : Garde, « Clés, accès et téléphones »."
      : "Accorder vaut pour cette action exacte, une seule fois.")));
}
