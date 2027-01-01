// @ts-check
/**
 * « Essayer ce téléphone » (audit F9) : cinq essais, un par écran, une seule chose à faire à la fois.
 *
 * Ce que le téléphone peut constater se valide seul (le micro capte, le réseau a changé, la notification a été touchée) ; le
 * reste se demande. Chaque résultat part au PC : l'état d'un téléphone ne se devine pas depuis la machine qui lui envoie.
 */
import { V1 } from "./noyau.js";
import { h, ilYA } from "./rendu.js";
import * as notifications from "./notifications.js";

/** @typedef {{ api: { json(c: string, o?: any): Promise<any> }, retour: () => HTMLElement }} Contexte */
/** @typedef {{ ok: boolean, detail: string }} Resultat */

export const ESSAIS = /** @type {const} */ ([
  ["liaison", "La liaison avec le PC"],
  ["micro", "Le micro"],
  ["son", "Le son"],
  ["notification", "La notification, écran verrouillé"],
  ["reseau", "Le passage du Wi-Fi à la 4G"],
]);

/** L'essai en cours survit au verrouillage de l'écran et au rechargement qu'Android provoque parfois. */
const CLE = "hermes.essais";
/** @returns {{ i: number, resultats: Record<string, Resultat>, envoyee?: boolean }} */
export function lireSeance(stockage = globalThis.sessionStorage) {
  try { return { i: 0, resultats: {}, ...JSON.parse(stockage.getItem(CLE) ?? "{}") }; } catch { return { i: 0, resultats: {} }; }
}
const garder = (/** @type {any} */ s) => { try { sessionStorage.setItem(CLE, JSON.stringify(s)); } catch { /* navigation privée */ } };

/** Le volume le plus fort entendu en `secondes`, de 0 à 1. */
async function ecouter(/** @type {(v: number) => void} */ montrer, secondes = 4) {
  const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
  const ctx = new AudioContext();
  try {
    const a = ctx.createAnalyser();
    ctx.createMediaStreamSource(flux).connect(a);
    const t = new Float32Array(a.fftSize);
    let max = 0;
    for (const fin = performance.now() + secondes * 1000; performance.now() < fin;) {
      a.getFloatTimeDomainData(t);
      const v = Math.sqrt(t.reduce((s, x) => s + x * x, 0) / t.length);
      max = Math.max(max, v);
      montrer(Math.min(1, v * 8));
      await new Promise((r) => setTimeout(r, 80));
    }
    return max;
  } finally {
    flux.getTracks().forEach((p) => p.stop());
    await ctx.close();
  }
}

/** Trois notes montantes : il suffit de les entendre, aucun modèle de voix n'a à se charger. */
async function sonner() {
  const ctx = new AudioContext();
  [440, 554, 659].forEach((f, i) => {
    const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime + i * 0.35;
    o.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.4, t + 0.03); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.32);
    o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + 0.34);
  });
  await new Promise((r) => setTimeout(r, 1400));
  await ctx.close();
}

const typeReseau = () => /** @type {any} */ (navigator).connection?.type ?? "";

/** Attend que le réseau change, puis mesure le temps avant la première réponse du PC. @returns {Promise<Resultat>} */
export async function suivreLeReseau(/** @type {Contexte["api"]} */ api, dire = (/** @type {string} */ _t) => {}, o = { type: typeReseau, pause: 700, delai: 90_000, maintenant: () => performance.now() }) {
  const depart = o.type(), debut = o.maintenant();
  let coupure = 0;
  while (o.maintenant() - debut < o.delai) {
    await new Promise((r) => setTimeout(r, o.pause));
    let repond = true;
    try { await api.json(`${V1}/mobile/me`); } catch { repond = false; }
    if (!repond && !coupure) { coupure = o.maintenant(); dire("Liaison coupée, j'attends qu'elle revienne…"); }
    const change = depart && o.type() && o.type() !== depart;
    if (repond && (coupure || change)) {
      const s = coupure ? Math.round((o.maintenant() - coupure) / 100) / 10 : 0;
      return { ok: true, detail: coupure ? `Hermes a répondu de nouveau après ${String(s).replace(".", ",")} s` : "aucune coupure ressentie" };
    }
  }
  return { ok: false, detail: coupure ? "Hermes n'a plus répondu une fois le Wi-Fi coupé" : "le réseau n'a pas changé en une minute et demie" };
}

/** Déverrouiller l'écran ou retrouver le réseau redessine la page : c'est justement ce que deux essais provoquent. */
let enCours = false;

/** @param {HTMLElement} c @param {Contexte} x */
export async function montrerEssais(c, x) {
  if (enCours && c.querySelector("[data-essai]")) return;
  const s = lireSeance();
  const dessiner = () => montrerEssais(c, x);
  const noter = async (/** @type {Resultat} */ r) => {
    enCours = false;
    s.resultats[ESSAIS[s.i][0]] = r;
    s.i += 1;
    delete s.envoyee;
    garder(s);
    if (s.i >= ESSAIS.length) await x.api.json(`${V1}/mobile/essais`, { method: "POST", json: { resultats: s.resultats } }).catch(() => {});
    await dessiner();
  };

  if (s.i >= ESSAIS.length) {
    const rates = ESSAIS.filter(([id]) => !s.resultats[id]?.ok).length;
    c.replaceChildren(h("main", {}, x.retour(),
      h("h1", {}, rates ? `${rates} essai${rates > 1 ? "s" : ""} à revoir` : "Ce téléphone est prêt"),
      ...ESSAIS.map(([id, nom]) => h("div", { class: "ligne" }, h("span", {}, `${s.resultats[id]?.ok ? "Bon" : "À revoir"} : ${nom.toLowerCase()}`), h("span", { class: "doux" }, s.resultats[id]?.detail ?? ""))),
      h("p", { class: "doux" }, "Le résultat est aussi sur le PC : Garde, « Clés, accès et téléphones »."),
      h("button", { onclick: () => { garder({ i: 0, resultats: {} }); void dessiner(); } }, "Recommencer")));
    return;
  }

  const [id, nom] = ESSAIS[s.i];
  const etat = h("p", { role: "status" });
  const gestes = h("div", { class: "boutons" });
  const bouton = (/** @type {string} */ t, /** @type {() => unknown} */ f, classe = "") => h("button", { class: classe, onclick: f }, t);
  const demander = (/** @type {string} */ q, /** @type {string} */ oui, /** @type {string} */ non) => {
    enCours = false;
    etat.textContent = q;
    gestes.replaceChildren(bouton("Oui", () => noter({ ok: true, detail: oui }), "principal"), bouton("Non", () => noter({ ok: false, detail: non })));
  };
  const arrivee = () => demander("La notification est-elle arrivée écran verrouillé ?", "vue écran verrouillé", "pas arrivée écran verrouillé");
  const essayer = (/** @type {() => Promise<void>} */ f) => async () => {
    gestes.replaceChildren();
    enCours = true;
    try { await f(); } catch (e) {
      enCours = false;
      const raison = e instanceof Error ? e.message : String(e);
      etat.textContent = `Impossible : ${raison}`;
      gestes.replaceChildren(bouton("Réessayer", dessiner, "principal"), bouton("Passer", () => noter({ ok: false, detail: raison })));
    }
  };

  /** @type {Record<string, [string, string, () => Promise<void>]>} */
  const ecrans = {
    liaison: ["Hermes doit répondre vite.", "Mesurer", async () => {
      const t = performance.now();
      for (let i = 0; i < 5; i++) await x.api.json(`${V1}/mobile/me`);
      const ms = Math.round((performance.now() - t) / 5);
      await noter({ ok: ms < 1500, detail: `${ms} ms par réponse${typeReseau() ? `, en ${typeReseau() === "cellular" ? "4G" : typeReseau()}` : ""}` });
    }],
    micro: ["Appuie, puis dis une phrase pendant quatre secondes.", "Écouter", async () => {
      const m = /** @type {HTMLMeterElement} */ (h("meter", { min: "0", max: "1", value: "0", "aria-label": "Volume entendu" }));
      etat.replaceChildren("Parle maintenant ", m);
      const max = await ecouter((v) => { m.value = v; });
      await noter({ ok: max > 0.01, detail: max > 0.01 ? "ta voix est captée" : "rien d'audible : micro coupé ou autorisation refusée" });
    }],
    son: ["Monte le volume. Trois notes vont jouer.", "Jouer", async () => { await sonner(); demander("Tu les as entendues ?", "trois notes entendues", "aucun son entendu"); }],
    notification: ["Appuie, puis verrouille l'écran. Une notification arrive dans 15 secondes : touche-la.", "Envoyer dans 15 secondes", async () => {
      await notifications.activer(x.api);
      await x.api.json(`${V1}/mobile/push/essai`, { method: "POST", json: {} });
      s.envoyee = true;
      garder(s);
      etat.textContent = "Verrouille l'écran maintenant.";
      setTimeout(() => { if (etat.isConnected) arrivee(); }, 20_000);
      enCours = false;
    }],
    reseau: ["Appuie, puis coupe le Wi-Fi du téléphone. Reviens ici.", "Commencer", async () => {
      etat.textContent = "Coupe le Wi-Fi maintenant…";
      await noter(await suivreLeReseau(x.api, (t) => { etat.textContent = t; }));
    }],
  };
  const [consigne, action, faire] = ecrans[id];
  gestes.append(bouton(action, essayer(faire), "principal"), bouton("Passer", () => noter({ ok: false, detail: "passé" })));
  c.replaceChildren(h("main", { "data-essai": id }, x.retour(), h("p", { class: "doux" }, `Essai ${s.i + 1} sur ${ESSAIS.length}`), h("h1", {}, nom), h("p", {}, consigne), etat, gestes));
  if (id === "notification" && s.envoyee) arrivee();
  if (id === "liaison") {
    const avant = await x.api.json(`${V1}/mobile/essais`).catch(() => null);
    if (avant?.essais && gestes.isConnected) gestes.after(h("p", { class: "doux" }, `Dernière séance ${ilYA(avant.essais.le)}.`));
  }
}

/** La notification d'essai a été touchée : l'essai est réussi sans rien demander. */
export function notificationTouchee() {
  const s = lireSeance();
  if (ESSAIS[s.i]?.[0] !== "notification") return;
  s.resultats.notification = { ok: true, detail: "reçue et touchée" };
  s.i += 1;
  delete s.envoyee;
  garder(s);
}
