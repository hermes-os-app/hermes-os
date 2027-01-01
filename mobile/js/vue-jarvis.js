// @ts-check
/**
 * Le mode Jarvis : la figure, ce qu'il dit en sous-titre, une carte à la fois. Le micro reste ouvert tant que l'écran
 * est affiché (`.scratch/jarvis-hud/spec.md`).
 *
 * Rien ne décide ici : le backend aiguille chaque phrase et envoie des cartes d'un catalogue fermé. Une carte inconnue
 * ne s'affiche pas, et une adresse n'est suivie que sur un toucher, sauf quand l'opérateur vient de le demander.
 */
import { vider } from "./hors-ligne.js";
import { V1 } from "./noyau.js";
import { Jarvis } from "./jarvis.js";
import { figure } from "./figure.js";
import { ALLURES } from "./orbe-allures.js";
import { couronne } from "./couronne.js";
import { h, texteRiche, titreLisible, pastille } from "./rendu.js";
import { pluriel, nomModele } from "./noms.js";
import { releverAttente } from "./vue-accords.js";
import * as push from "./notifications.js";

/** @typedef {ReturnType<typeof import("./noyau.js").client>} Client */
/** @typedef {ReturnType<typeof import("./noyau.js").magasin>} Magasin */

/** Des pictogrammes au trait, dessinés en `currentColor`. */
const TRACES = /** @type {Record<string, string>} */ ({
  micro: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
  envoyer: "M12 19V5M5.5 11.5 12 5l6.5 6.5",
  image: "M3 7h4l2-3h6l2 3h4v13H3zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8",
  stop: "M7 7h10v10H7z",
  voix: "M4 9.5h3.5L12 6v12l-4.5-3.5H4zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11",
  muet: "M4 9.5h3.5L12 6v12l-4.5-3.5H4zM16 9.5l5 5M21 9.5l-5 5",
  grille: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.6 3.7 5.6 3.7 9s-1.2 6.4-3.7 9c-2.5-2.6-3.7-5.6-3.7-9S9.5 5.6 12 3z",
  cible: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9zM12 11.2a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6z",
  boucle: "M4 12a8 8 0 0 1 13.7-5.6L20 8.5M20 4v4.5h-4.5M20 12a8 8 0 0 1-13.7 5.6L4 15.5M4 20v-4.5h4.5",
  pouls: "M3 12h4l2.5-6 4 12 2.5-6H21",
  bouclier: "M12 3 5 6v5.5c0 4.3 3 7.9 7 9.5 4-1.6 7-5.2 7-9.5V6z",
  plus: "M12 5v14M5 12h14",
  clavier: "M3 7h18v10H3zM6.5 10.5h.01M10 10.5h.01M13.5 10.5h.01M17 10.5h.01M8 14h8",
  reglages: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
  "micro-off": "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 4.5 2.6M15 11V6a3 3 0 0 0-3-3M5.5 11a6.5 6.5 0 0 0 10.6 5M18.5 11a6.5 6.5 0 0 1-.5 2.5M12 17.5V21M4 4l16 16",
  historique: "M12 8v4.5l3 2M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5M3.5 4v4.5H8",
  fermer: "M6 6l12 12M18 6 6 18",
  cloche: "M12 3a2 2 0 0 0-2 2v.6C7.6 6.3 6 8.7 6 11.5V16l-2 2v1h16v-1l-2-2v-4.5c0-2.8-1.6-5.2-4-6V5a2 2 0 0 0-2-2zM9.5 20a2.5 2.5 0 0 0 5 0",
  "cloche-off": "M12 3a2 2 0 0 0-2 2v.6C7.6 6.3 6 8.7 6 11.5V16l-2 2v1h12M18 15.5V11.5c0-2.8-1.6-5.2-4-6V5a2 2 0 0 0-2-2 2 2 0 0 0-1.8 1.1M9.5 20a2.5 2.5 0 0 0 5 0M4 4l16 16",
});

/** @param {string} nom */
function icone(nom) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("ic");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", TRACES[nom] ?? "");
  svg.append(p);
  return svg;
}

/** Le moniteur rend des Go décimaux (octets / 1e9) : la RX 6800 y fait
 *  « 17,2 », ce que personne ne reconnaît. Le Cockpit et CLAUDE.md parlent
 *  en Gio (15,98) ; le téléphone aussi. @param {number} go */
export function gio(go) {
  return (go * 1e9 / 2 ** 30).toFixed(1);
}

/** « ornith-1.5-9b-mtp-192k · Hermes Agent » : le modèle et le moteur qui
 *  ont produit une réponse, tels que le routage les a servis. */
function libelleProvenance(/** @type {string} */ modele, /** @type {string} */ moteur) {
  const m = moteur.startsWith("hermes-agent") ? "Hermes Agent" : moteur ? "direct" : "";
  return [modele, m].filter(Boolean).join(" · ");
}

const AU_REPOS = new Set(["repos", "erreur", "refuse", "interrompu", "accord"]);
/** Au-delà, une réponse n'est plus un sous-titre : elle part dans une carte « Lire tout ». */
/** Ce que l'opérateur attendait d'une réponse ratée (`backend/jarvis/erreurs.py`). @type {[string, string][]} */
const ATTENDUS = [["discuter", "Juste discuter"], ["foyer", "Mes affaires"], ["maison", "L'état de Hermes OS"], ["agir", "Une action"],
  ["web", "Internet"], ["carnet", "Mon carnet"], ["entendu", "Mal entendu"], ["rien", "Je ne te parlais pas"], ["faux", "Réponse fausse"]];
const SOUS_TITRE_MAX = 220;
const SOUS_TITRE_S = 9;
const CARTES = new Set(["sources", "lien", "meteo", "minuteur", "rappel", "note", "liste", "agenda", "itineraire", "appel",
  "sms", "texte", "page", "souvenirs", "point", "pc", "systeme"]);

/** La coquille Android, si elle est là : le web de secours fonctionne sans.
 *  @returns {any} */
/** Les sites dont une adresse est une vidéo : le décortiqueur du Studio ne s'offre que là. */
const VIDEOS = /^https:\/\/([\w-]+\.)*(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|vimeo\.com|dailymotion\.com|x\.com|reddit\.com)\//i;
const SILENCE_MAX_MS = 10 * 60_000;
const android = () => /** @type {any} */ (window).HermesAndroid ?? null;

/** @param {string} activite */
function libelleDe(activite) {
  return /** @type {Record<string, any>} */ (ALLURES)[activite]?.libelle ?? "";
}

/** Un sous-titre est du texte : `#` et `**` ne se lisent pas, seule la carte met en forme.
 * @param {string} t */
function plat(t) {
  return t.replace(/^#+\s+/gm, "").replace(/[*`]/g, "").replace(/\s+/g, " ").trim();
}

/** Le début d'un texte, coupé sur une phrase. @param {string} t */
function debut(t) {
  const coupe = plat(t).slice(0, SOUS_TITRE_MAX);
  const fin = Math.max(coupe.lastIndexOf(". "), coupe.lastIndexOf(" : "));
  return fin > 60 ? coupe.slice(0, fin + 1) : `${coupe.slice(0, coupe.lastIndexOf(" "))}…`;
}

/**
 * @param {HTMLElement} racine
 * @param {{ api: Client, memoire: Magasin, portees: string[],
 *   ouvrirCockpit(vue?: string, cible?: string): void, signaler(texte: string): void, pc?: boolean, essayer(): void, oublier(): Promise<void> }} ctx
 */
export function montrerJarvis(racine, ctx) {
  const { api, memoire, portees } = ctx;
  const permis = (/** @type {string} */ p) => !p || portees.includes(p);
  let repos = ctx.pc ? "Clique pour parler" : "Touche pour parler";

  // ── En-tête ────────────────────────────────────────────────────────────
  const connexion = h("span", { id: "connexion", class: "connexion hors-ligne", role: "status" }, "hors ligne");
  /** Un bouton de la Couronne : son icône, que `couronne.js` redessine en braises, et son nom écrit dessous.
   * @param {string} trace @param {string} nom @param {string} dit @param {Record<string, any>} attrs @param {string} [genre] */
  const braise = (trace, nom, dit, attrs, genre = "") => h("button", { class: `j-icone j-braise ${genre}`, "aria-label": dit, ...attrs },
    h("span", { class: "j-rond" }, icone(trace)), h("span", { class: "j-lib" }, nom));
  let gardeSeule = true;
  const boutonAccords = braise("bouclier", "Garde", "Garde", { hidden: !permis("approvals") || undefined,
    // Sur le PC, la liste est déjà au Foyer. Au téléphone, le bouclier ouvre l'écran qui montre tout ce qu'il compte.
    onclick: () => (ctx.pc ? void j.traiter("Quels accords attendent ?", { commande: "approval.list" })
      : ctx.ouvrirCockpit(gardeSeule ? "governance" : "dashboard")) });
  const bascule = braise("grille", ctx.pc ? "Chat" : "Hermes OS", ctx.pc ? "Revenir au chat" : "Ouvrir Hermes OS", { onclick: () => ctx.ouvrirCockpit() });
  const boutonOptions = braise("reglages", "Options", "Options", { onclick: () => void ouvrirOptions() });

  // ── Scène ──────────────────────────────────────────────────────────────
  const taches = h("div", { class: "j-taches", hidden: "" });
  const boutonFigure = h("button", { class: "j-figure", "aria-label": "Parler à Hermes" });
  // `translate="no"` : ce que l'opérateur et Hermes disent ne se traduit pas, l'écran oui (`langue.js`).
  const dit = h("p", { class: "j-dit", translate: "no" });
  const sousTitre = h("p", { class: "j-sous-titre", "aria-live": "polite", translate: "no" });
  const etatLigne = h("p", { class: "j-etat" }, repos);
  /** L'état tel qu'il est écrit ici : relu dans la page, il serait déjà traduit. */
  let etatDit = repos;
  const poserEtat = (/** @type {string} */ t) => { etatDit = t; etatLigne.textContent = t; };
  const emplacement = h("div", { class: "j-emplacement" });

  // ── Pupitre ────────────────────────────────────────────────────────────
  const saisie = /** @type {HTMLTextAreaElement} */ (h("textarea", { rows: "1", placeholder: "Écrire à Hermes",
    enterkeyhint: "send", "aria-label": "Message à Hermes" }));
  const boutonEnvoi = h("button", { class: "j-envoi", "aria-label": "Envoyer" }, icone("envoyer"));
  const compose = h("div", { class: "j-compose", hidden: "" }, saisie, boutonEnvoi);
  const boutonMicro = braise("micro", "Parler", "Parler à Hermes", { "data-dit": "Parler à Hermes" }, "grand");
  const boutonClavier = braise("clavier", "Écrire", "Écrire", {
    onclick: () => { compose.toggleAttribute("hidden"); if (!compose.hidden) saisie.focus(); } });
  // Réduite ici : une photo de téléphone pèse 4 Mo, Omni n'en voit pas plus à 1600 px, et le réseau mobile est compté.
  const choixImage = h("input", { type: "file", accept: "image/*", hidden: true, onchange: async () => {
    const f = /** @type {HTMLInputElement} */ (choixImage).files?.[0];
    /** @type {HTMLInputElement} */ (choixImage).value = "";
    if (!f) return;
    const img = await createImageBitmap(f);
    const r = Math.min(1, 1600 / Math.max(img.width, img.height));
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * r);
    c.height = Math.round(img.height * r);
    c.getContext("2d")?.drawImage(img, 0, 0, c.width, c.height);
    void j.regarder(c.toDataURL("image/jpeg", 0.85));
  } });
  const boutonImage = braise("image", "Image", "Montrer une image", {
    onclick: () => /** @type {HTMLInputElement} */ (choixImage).click() });
  const boutonHistorique = braise("historique", "Historique", "Historique", { onclick: () => ouvrirFeuille(feuilleHistorique) });
  const boutonNouvelle = braise("plus", "Nouveau", "Nouvelle conversation", { hidden: !permis("chat") || undefined,
    onclick: () => nouvelleConversation() });

  const histoire = h("section", { class: "j-histoire" });
  const lecture = h("div", { class: "j-lecture", translate: "no" });
  const options = h("div", { class: "j-options" });
  const feuilleHistorique = feuille("Historique", histoire);
  const feuilleLecture = feuille("Lecture", lecture);
  const feuilleOptions = feuille("Options", options);

  const ecran = h("main", { class: "j" },
    h("header", { class: "j-tete" }, h("h1", { class: "j-mot" }, "HERMES"),
      h("div", { class: "j-outils" }, boutonOptions, connexion), h("div", { class: "j-outils" }, boutonAccords, bascule)),
    taches,
    h("section", { class: "j-scene" }, boutonFigure, h("div", { class: "j-legende" }, dit, sousTitre, etatLigne)),
    emplacement,
    h("footer", { class: "j-pupitre" }, compose,
      h("div", { class: "j-rangee" }, choixImage, boutonNouvelle, boutonImage, boutonMicro, boutonClavier, boutonHistorique)),
    feuilleHistorique, feuilleLecture, feuilleOptions);
  racine.replaceChildren(ecran);

  /** @param {string} titre @param {HTMLElement} contenu */
  function feuille(titre, contenu) {
    const f = h("aside", { class: "j-feuille", hidden: "" },
      h("header", {}, h("h2", {}, titre),
        h("button", { class: "j-icone", "aria-label": "Fermer", onclick: () => f.setAttribute("hidden", "") }, icone("fermer"))),
      contenu);
    return f;
  }
  /** @param {HTMLElement} f */
  function ouvrirFeuille(f) {
    f.removeAttribute("hidden");
    if (f === feuilleHistorique) histoire.scrollTop = histoire.scrollHeight;
  }

  // ── Sous-titres et historique ──────────────────────────────────────────

  let effacer = /** @type {ReturnType<typeof setTimeout> | null} */ (null);
  /** La réponse en cours dans l'historique. @type {HTMLElement | null} */
  let reponseCourante = null;

  /** La dernière phrase de l'opérateur : ce qu'une « mauvaise réponse » corrige. */
  let derniereDemande = "";

  /** « Mauvaise réponse » sous une réponse : un choix, et la phrase devient une épreuve de Jarvis.
   * @param {HTMLElement} article @param {string} question @param {string} reponse */
  function poserSignalement(article, question, reponse) {
    if (!question) return;
    const zone = h("div", { class: "j-erreur" });
    const envoyer = async (/** @type {string} */ attendu) => {
      try {
        await api.json(`${V1}/mobile/jarvis/erreur`, { method: "POST", json: { question, reponse, attendu } });
        zone.replaceChildren(h("span", { class: "j-ligne" }, "Noté, j'en tiens compte dès maintenant."));
      } catch (e) { ctx.signaler(e instanceof Error ? e.message : String(e)); }
    };
    const ouvrir = h("button", { class: "j-signaler", onclick: () => zone.replaceChildren(
      h("span", { class: "j-ligne" }, "Tu attendais quoi ?"),
      ...ATTENDUS.map(([cle, nom]) => h("button", { class: "j-signaler", onclick: () => void envoyer(cle) }, nom))) }, "Mauvaise réponse");
    zone.append(ouvrir);
    article.append(zone);
  }

  function planifierEffacement() {
    if (effacer) clearTimeout(effacer);
    effacer = setTimeout(() => { sousTitre.textContent = ""; dit.textContent = ""; }, SOUS_TITRE_S * 1000);
  }

  /** @param {string} texte */
  function vers(texte) {
    const net = plat(texte);
    const fin = net.slice(-SOUS_TITRE_MAX);
    return fin.length < net.length ? `…${fin.slice(fin.indexOf(" ") + 1)}` : fin;
  }

  /** @param {HTMLElement} el */
  function archiver(el) {
    histoire.append(el);
    return el;
  }

  // ── Cartes : un catalogue fermé ────────────────────────────────────────

  /** @type {HTMLElement | null} */
  let carteActive = null;
  let decompte = /** @type {ReturnType<typeof setInterval> | null} */ (null);

  /** @param {string} url @param {string} genre */
  function ouvrirAdresse(url, genre = "") {
    const a = android();
    const toile = /^https?:/.test(url) && genre !== "itineraire";
    if (a) {
      if (toile) a.ouvrirPage(url); else a.ouvrirExterne(url);
    } else if (toile || ctx.pc) {
      window.open(url, "_blank", "noopener");
    } else {
      location.href = url;
    }
  }

  /** Une commande qui passe par la conversation : un toucher suffit à l'ouvrir. @param {Record<string, unknown>} c */
  async function commander(c) {
    if (!j.direct) await j.basculerDirect();
    j.direct?.envoyer(c);
  }

  /** @param {any} a @param {any} c */
  async function agir(a, c) {
    if (a.genre === "dire") return void j.traiter(a.texte);
    if (a.genre === "regarder") return void j.regarder(a.image);
    if (a.genre === "decortiquer") {
      const r = await api.json(`${V1}/studio/decortiquer`, { method: "POST", json: { url: a.url } }).catch((e) => ({ success: false, error: e instanceof Error ? e.message : "" }));
      return void poserCarte(fabriquer({ genre: "texte", titre: r.success ? "Vidéo en route vers le Studio" : "Vidéo refusée",
        lignes: [r.success ? "Elle se range dans le projet « References », puis ses plans sont mesurés." : r.error || "Le PC n'a pas répondu."] }));
    }
    if (a.genre === "ouvrir") return ouvrirAdresse(a.url, c.genre);
    if (a.genre === "lire" && !j.direct) {
      const r = await api.json(`${V1}/mobile/jarvis/page`, { method: "POST", json: { url: a.url } }).catch(() => null);
      if (r) montrerLecture(r.titre, r.texte);
      else ouvrirAdresse(a.url);
      return;
    }
    if (a.genre === "annuler" && !j.direct) {
      await api.brut(`${V1}/mobile/jarvis/carnet/${encodeURIComponent(a.id)}`, { method: "DELETE" }).catch(() => null);
      return;
    }
    await commander({ type: "action", action: a.genre, id: a.id, url: a.url });
  }

  /** @param {string} titre @param {string} texte */
  function montrerLecture(titre, texte) {
    lecture.replaceChildren(h("h3", {}, titre), texteRiche(texte));
    lecture.scrollTop = 0;
    ouvrirFeuille(feuilleLecture);
  }

  /** @param {any} c */
  function fabriquer(c) {
    /** @type {(Node | null)[]} */
    const contenu = [];
    if (c.fin_a) contenu.push(h("p", { class: "j-chrono" }, "—"));
    for (const l of c.lignes ?? []) contenu.push(h("p", { class: "j-ligne" }, l));
    if (c.corps) {
      contenu.push(h("p", { class: "j-ligne", translate: "no" }, debut(c.corps)),
        h("button", { class: "j-action", onclick: () => montrerLecture(c.titre, c.corps) }, "Lire tout"));
    }
    const actions = (c.actions ?? []).map((/** @type {any} */ a) => h("button", {
      class: `j-action${a.genre === "annuler" || a.genre === "ecarter" ? " discret" : ""}`,
      onclick: (/** @type {Event} */ e) => {
        if (a.genre !== "ecarter") void agir(a, c);
        if (a.genre === "annuler" || a.genre === "ecarter" || a.genre === "regarder") /** @type {HTMLElement} */ (e.currentTarget).closest(".j-carte")?.remove();
      } }, a.libelle));
    if (c.repliee) {
      const detail = h("div", { class: "j-detail", hidden: "" }, ...contenu, h("div", { class: "j-suite" }, ...actions));
      return h("article", { class: `j-carte ${c.genre}` },
        h("button", { class: "j-repere", onclick: () => detail.toggleAttribute("hidden") }, c.titre), detail);
    }
    return h("article", { class: `j-carte ${c.genre}` }, h("h3", {}, c.titre), ...contenu,
      actions.length ? h("div", { class: "j-suite" }, ...actions) : null);
  }

  /** @param {HTMLElement} el @param {number} [finA] */
  function poserCarte(el, finA) {
    if (decompte) clearInterval(decompte);
    decompte = null;
    if (carteActive) archiver(carteActive);
    carteActive = el;
    emplacement.replaceChildren(el);
    if (finA) {
      const chrono = /** @type {HTMLElement} */ (el.querySelector(".j-chrono"));
      const battre = () => {
        const s = Math.max(0, Math.round(finA - Date.now() / 1000));
        chrono.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      };
      battre();
      decompte = setInterval(battre, 1000);
    }
  }

  /** @param {any} r */
  function carteResultat(r) {
    const suite = [];
    const d = r.donnees ?? {};
    if (r.ok && r.command === "mission.create" && d.mission_id) {
      suite.push(h("button", { class: "j-action", onclick: () => j.traiter("Démarre la mission",
        { commande: "mission.start", arguments: { mission_id: d.mission_id } }) }, "Démarrer la mission"));
    }
    if (r.ok && /^(mission|travail)\./.test(r.command ?? "")) {
      suite.push(h("button", { class: "j-action discret",
        onclick: () => ctx.ouvrirCockpit("factory") },
      "Voir dans Hermes OS"));
    }
    return h("article", { class: `j-carte systeme ${r.ok ? "ok" : "refus"}` }, h("p", { class: "j-ligne" }, String(r.message ?? "")),
      suite.length ? h("div", { class: "j-suite" }, ...suite) : null);
  }

  // Micro ouvert sans parole depuis dix minutes : il se ferme, écran allumé ou non (D26).
  let veille = /** @type {ReturnType<typeof setTimeout> | null} */ (null);
  const prolonger = (/** @type {boolean} */ ouvert) => {
    if (veille) clearTimeout(veille);
    veille = ouvert ? setTimeout(() => j.fermerDirect(), SILENCE_MAX_MS) : null;
  };

  const j = new Jarvis(api, {
    etat(texte, activite = "repos", compte = "") {
      if (veille) prolonger(true);
      vivante.poser(activite);
      ecran.dataset.activite = activite;
      const libelle = libelleDe(activite);
      // « Hermes Eyes regarde l'image… » porte déjà son sujet.
      poserEtat((AU_REPOS.has(activite) && activite !== "repos" ? texte : !libelle ? texte : libelle.startsWith("Hermes ") ? libelle : `Hermes ${libelle}`) + compte);
      const occupe = !AU_REPOS.has(activite) && !(activite === "ecoute" && j.direct);
      ecran.classList.toggle("occupe", occupe);
      ecran.classList.toggle("ecoute", activite === "ecoute");
      ajusterMicro();
    },
    transcription(t) {
      reponseCourante = null;
      dit.textContent = t;
      derniereDemande = t;
      sousTitre.textContent = "";
      archiver(h("article", { class: "m moi", translate: "no" }, t));
      planifierEffacement();
    },
    reponse(t, fin) {
      if (!reponseCourante) reponseCourante = archiver(h("article", { class: "m hermes" }, h("div", { class: "j-corps", translate: "no" })));
      /** @type {HTMLElement} */ (reponseCourante.firstChild).replaceChildren(texteRiche(t));
      sousTitre.textContent = vers(t);
      if (fin) {
        poserSignalement(/** @type {HTMLElement} */ (reponseCourante), dit.textContent || derniereDemande, t);
        reponseCourante = null;
        if (t.length > SOUS_TITRE_MAX) {
          sousTitre.textContent = debut(t);
          poserCarte(fabriquer({ genre: "texte", titre: "Réponse", corps: t }));
        }
        planifierEffacement();
      }
    },
    direct(ouvert) {
      android()?.ecoute(ouvert);
      prolonger(ouvert);
      ecran.classList.toggle("direct", ouvert);
      boutonFigure.setAttribute("aria-label", ouvert ? "Interrompre Hermes" : "Parler à Hermes");
      if (!ouvert) poserEtat(repos);
    },
    modele(nom) { telModele = nom; },
    voixSimple() { passerEnVoixSimple(); },
    carte(c) {
      if (!CARTES.has(c?.genre)) return;
      poserCarte(fabriquer(c), c.fin_a);
    },
    ouvrir(url) {
      if (url === "fermer") {
        android()?.fermerPage();
        feuilleLecture.setAttribute("hidden", "");
      } else {
        // Sans coquille, le navigateur refuse une ouverture sans toucher : la carte porte le bouton.
        android()?.ouvrirPage(url);
      }
    },
    proposition(p) {
      emplacement.querySelectorAll(".j-carte.proposition").forEach((el) => el.remove());
      if (!p) return;
      poserCarte(h("article", { class: "j-carte proposition" }, h("h3", {}, "À confirmer"), h("p", { class: "j-ligne" }, p.libelle),
        h("div", { class: "j-suite" },
          h("button", { class: "j-action principal", onclick: () => j.confirmer(p.id) }, "Confirmer"),
          h("button", { class: "j-action discret", onclick: () => j.annulerProposition() }, "Annuler"))));
    },
    resultat(r) {
      reponseCourante = null;
      poserCarte(carteResultat(r));
      if (r.command?.startsWith("approval") || /^(mission|travail)\./.test(r.command ?? "")) {
        void releverTravail();
      }
    },
  }, memoire);
  j.voixActive = localStorage.getItem("hermes.mobile.voix") !== "0";
  j.genreVoix = localStorage.getItem("hermes.mobile.genre-voix") === "female" ? "female" : "male";
  const vivante = figure(boutonFigure, () => j.niveau());

  /** Sans Omni sur le PC, la voix passe par la dictée : on maintient pour parler. Montrer une image demande la conversation
   *  directe : son bouton ne ferait rien. */
  function passerEnVoixSimple() {
    const avant = repos;
    j.degrade = true;
    repos = "Maintiens pour parler";
    if (etatDit === avant) poserEtat(repos);
    boutonFigure.setAttribute("aria-label", "Maintenir pour parler à Hermes");
    boutonImage.toggleAttribute("hidden", true);
    ajusterMicro();
  }

  // ── Au volant : trois grands boutons, rien à lire ─────────────────────

  // En voix simple, un toucher commence et le suivant envoie : au volant, on ne garde pas le doigt sur l'écran.
  const grosMicro = h("button", { class: "j-gros",
    onclick: () => void (!j.degrade ? j.basculerDirect() : j.appuye ? j.relacher() : j.ecouter()) }, "Parler");
  const grosEtat = h("p", { class: "j-gros-etat", role: "status" });
  const voiture = h("section", { class: "j-voiture", "aria-label": "Mode voiture" }, grosEtat, grosMicro,
    h("div", { class: "j-gros-rangee" },
      h("button", { class: "j-gros petit", onclick: () => j.interrompre() }, "Tais-toi"),
      h("button", { class: "j-gros petit", onclick: () => void j.traiter("Lis-moi le briefing") }, "Briefing"),
      h("button", { class: "j-gros petit", onclick: () => conduire(false) }, "Quitter")));
  const suivreVoiture = () => {
    grosMicro.textContent = j.direct ? "Couper le micro" : j.degrade && j.appuye ? "J'ai fini" : "Parler";
    grosEtat.textContent = etatDit;
  };
  const regard = new MutationObserver(suivreVoiture);
  /** @param {boolean} oui */
  function conduire(oui) {
    android()?.voiture?.(oui);
    if (!oui) { regard.disconnect(); voiture.remove(); return; }
    feuilleOptions.setAttribute("hidden", "");
    ecran.append(voiture);
    regard.observe(etatLigne, { childList: true, characterData: true, subtree: true });
    regard.observe(ecran, { attributes: true, attributeFilter: ["class"] });
    suivreVoiture();
    if (!j.direct && !j.degrade) void j.basculerDirect();
  }

  // ── Saisie et micro ────────────────────────────────────────────────────

  function envoyer() {
    const t = saisie.value.trim();
    if (!t) return;
    saisie.value = "";
    ajuster();
    if (ecran.classList.contains("occupe")) j.interrompre();
    void j.traiter(t);
  }

  function ajuster() {
    saisie.style.height = "auto";
    saisie.style.height = `${Math.min(saisie.scrollHeight, 132)}px`;
  }

  saisie.addEventListener("input", ajuster);
  saisie.addEventListener("keydown", (e) => {
    const k = /** @type {KeyboardEvent} */ (e);
    if (k.key === "Enter" && !k.shiftKey) { k.preventDefault(); envoyer(); }
  });
  boutonEnvoi.addEventListener("click", envoyer);

  // Un toucher ouvre le micro, qui reste ouvert ; ensuite la figure coupe Jarvis. Omni absent, le repli reprend
  // « maintenir pour parler », sans mode à choisir (D9). pointer* couvre doigt et souris.
  const relacher = () => { if (j.degrade) void j.relacher(); };
  boutonFigure.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (j.degrade) {
      try { boutonFigure.setPointerCapture(e.pointerId); } catch { /* le relâchement global suffit */ }
      void j.ecouter();
    } else if (j.direct) {
      j.interrompre();
    } else {
      void j.basculerDirect();
    }
  });
  boutonFigure.addEventListener("pointerup", relacher);
  boutonFigure.addEventListener("pointercancel", relacher);
  // Le clavier et les lecteurs d'écran n'envoient aucun pointeur, seulement un `click` sans coordonnée (`detail` à 0).
  boutonFigure.addEventListener("click", (e) => {
    if (e.detail !== 0) return;
    if (j.degrade) void (j.appuye ? j.relacher() : j.ecouter());
    else if (j.direct) j.interrompre();
    else void j.basculerDirect();
  });
  boutonFigure.addEventListener("contextmenu", (e) => e.preventDefault());

  /** Le grand bouton dit ce qu'il fera : ouvrir la conversation, puis couper et rendre le micro. */
  function ajusterMicro() {
    const d = j.direct, ouvert = d ? !d.sourdine : j.degrade && !!j.appuye, coupe = !!d?.sourdine;
    const [nom, dit] = coupe ? ["Micro coupé", "Rendre le micro"] : d ? ["Micro ouvert", "Couper le micro"]
      : ouvert ? ["J'ai fini", "Envoyer ce que j'ai dit"] : ["Parler", "Parler à Hermes"];
    if (boutonMicro.dataset.dit === dit) return; // pas l'étiquette : traduite, elle ne serait jamais égale
    boutonMicro.dataset.dit = dit;
    boutonMicro.setAttribute("aria-label", dit);
    boutonMicro.classList.toggle("ouvert", ouvert);
    boutonMicro.classList.toggle("coupe", coupe);
    boutonMicro.querySelector(".j-lib")?.replaceChildren(nom);
    boutonMicro.querySelector(".j-rond")?.replaceChildren(icone(coupe ? "micro-off" : "micro"));
  }

  boutonMicro.addEventListener("click", () => {
    const d = j.direct;
    if (d) {
      d.sourdine = !d.sourdine;
      poserEtat(d.sourdine ? "Micro coupé" : "Je t'écoute");
    } else if (j.degrade) void (j.appuye ? j.relacher() : j.ecouter());
    else void j.basculerDirect();
    ajusterMicro();
  });
  const anneaux = couronne(ecran, ajusterMicro);

  // L'historique se lève d'un glissement vers le haut, depuis la scène.
  let departY = 0;
  const scene = /** @type {HTMLElement} */ (ecran.querySelector(".j-scene"));
  scene.addEventListener("touchstart", (e) => { departY = e.touches[0]?.clientY ?? 0; }, { passive: true });
  scene.addEventListener("touchend", (e) => {
    if (departY - (e.changedTouches[0]?.clientY ?? 0) > 70) ouvrirFeuille(feuilleHistorique);
  });

  function nouvelleConversation() {
    j.interrompre();
    j.direct?.envoyer({ type: "nouvelle" });
    memoire.poserSession("");
    histoire.replaceChildren();
    emplacement.replaceChildren();
    carteActive = null;
    reponseCourante = null;
    sousTitre.textContent = dit.textContent = "";
    j.aff.etat("Nouvelle conversation", "repos");
  }

  // ── Options ────────────────────────────────────────────────────────────

  let telModele = "";
  let telVram = "";

  /** @param {string} cle @param {any} valeur */
  async function regler(cle, valeur) {
    await api.json(`${V1}/mobile/jarvis/options`, { method: "PUT", json: { [cle]: valeur } }).catch((e) => ctx.signaler(String(e)));
    android()?.regler(JSON.stringify({ [cle]: valeur }));
  }

  /** @param {string} libelle @param {boolean} actif @param {(v: boolean) => void} surChange */
  function interrupteur(libelle, actif, surChange) {
    const c = /** @type {HTMLInputElement} */ (h("input", { type: "checkbox", checked: actif || undefined }));
    c.addEventListener("change", () => surChange(c.checked));
    return h("label", { class: "j-reglage" }, h("span", {}, libelle), c);
  }

  /** @param {string} libelle @param {string} valeur @param {string} type @param {(v: string) => void} surChange */
  function champ(libelle, valeur, type, surChange) {
    const c = /** @type {HTMLInputElement} */ (h("input", { type, value: valeur }));
    c.addEventListener("change", () => surChange(c.value.trim()));
    return h("label", { class: "j-reglage" }, h("span", {}, libelle), c);
  }

/** Un rappel qui revient le dit, comme Jarvis à la voix. @type {Record<string, string>} */
const RYTHMES = { jour: "tous les jours", "jours ouvrés": "du lundi au vendredi", semaine: "chaque semaine", mois: "chaque mois", an: "chaque année" };

  /** @param {string} titre @param {any[]} entrees @param {(e: any) => string} texte */
  function entreesCarnet(titre, entrees, texte) {
    if (!entrees.length) return null;
    return h("section", {}, h("h3", {}, titre), ...entrees.map((e) => {
      const ligne = h("div", { class: "j-entree" }, h("span", {}, texte(e)), h("button", { class: "j-icone", "aria-label": "Effacer",
        onclick: async () => {
          await api.brut(`${V1}/mobile/jarvis/carnet/${encodeURIComponent(e.id)}`, { method: "DELETE" }).catch(() => null);
          ligne.remove();
        } }, icone("fermer")));
      return ligne;
    }));
  }

  async function ouvrirOptions() {
    ouvrirFeuille(feuilleOptions);
    const c = await api.json(`${V1}/mobile/jarvis/carnet`).catch(() => null);
    const o = c?.options ?? {};
    const a = android();
    // L'application Android n'est pas livrée avec toutes les copies : sans elle, le lien menait à un fichier absent.
    const apk = !a && await fetch("./jarvis.apk", { method: "HEAD" }).then((r) => r.ok, () => false);
    const quand = (/** @type {number} */ ts) => new Date(ts * 1000).toLocaleString("fr-FR",
      { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const genre = /** @type {HTMLSelectElement} */ (h("select", {}, h("option", { value: "male" }, "Homme"), h("option", { value: "female" }, "Femme")));
    genre.value = j.genreVoix;
    genre.addEventListener("change", () => {
      localStorage.setItem("hermes.mobile.genre-voix", genre.value);
      j.choisirVoix(genre.value);
    });
    const combinaison = /** @type {HTMLSelectElement} */ (h("select", {}, ...Object.entries(c?.combinaisons ?? {}).map(
      ([cle, /** @type {any} */ v]) => h("option", { value: cle }, `${v.libelle} · ${v.detail}`))));
    combinaison.value = o.combinaison ?? "";
    combinaison.addEventListener("change", () => void regler("combinaison", combinaison.value));
    const cloche = h("button", { class: "j-action discret" }, "Notifications");
    cloche.addEventListener("click", async () => {
      try {
        if (await push.abonnement()) await push.desactiver(api);
        else await push.activer(api);
        cloche.textContent = (await push.abonnement()) ? "Notifications actives" : "Notifications coupées";
      } catch (e) { ctx.signaler(e instanceof Error ? e.message : String(e)); }
    });
    const blocs = [
      h("section", {}, h("button", { class: "j-action", onclick: () => conduire(true) }, "Mode voiture")),
      h("section", {}, h("h3", {}, "Voix"),
        h("label", { class: "j-reglage" }, h("span", {}, "Voix de Hermes"), genre),
        interrupteur("Réponse à voix haute", j.voixActive, (v) => {
          j.voixActive = v;
          if (j.direct) j.direct.muet = !v;
          if (!v) j.taire();
          localStorage.setItem("hermes.mobile.voix", v ? "1" : "0");
        })),
      h("section", {}, h("h3", {}, "Tâches"),
        h("label", { class: "j-reglage" }, h("span", {}, "Modèles des tâches"), combinaison),
        h("p", { class: "j-ligne" }, "Vaut pour la prochaine tâche. Omni reste à la voix.")),
      h("section", {}, h("h3", {}, "Quotidien"),
        champ("Ton prénom", o.prenom ?? "", "text", (v) => void regler("prenom", v)),
        champ("Ville de la météo", o.ville_meteo ?? "", "text", (v) => void regler("ville_meteo", v)),
        champ("Silence à partir de", o.silence_debut ?? "", "time", (v) => void regler("silence_debut", v)),
        champ("Silence jusqu'à", o.silence_fin ?? "", "time", (v) => void regler("silence_fin", v)),
        champ("Bilan du soir à (vide : jamais)", o.bilan_du_soir ?? "", "time", (v) => void regler("bilan_du_soir", v)),
        interrupteur("Prévenir d'un mail qui attend une réponse", o.alerte_mails !== false, (v) => void regler("alerte_mails", v)),
        push.disponible() ? cloche : null),
      a ? h("section", {}, h("h3", {}, "Téléphone"),
        interrupteur("Mot d'éveil « Hermes »", !!o.mot_eveil, (v) => void regler("mot_eveil", v)),
        interrupteur("Écoute en arrière-plan", o.voix_fond !== false, (v) => void regler("voix_fond", v)),
        a.microCasque ? interrupteur("Micro des écouteurs ou de la voiture", !!a.microCasque(), (v) => a.regler(JSON.stringify({ micro_casque: v }))) : null,
        a.lienIntegre?.() ? interrupteur("Se connecter au PC sans l'application Tailscale", a.lienIntegre() === "oui", (v) => a.regler(JSON.stringify({ lien: v }))) : null,
        a.scannerUnQr ? h("button", { class: "j-action discret", onclick: () => a.scannerUnQr() }, "Relier à un PC par un QR") : null,
        a.taperUnCode ? h("button", { class: "j-action discret", onclick: () => a.taperUnCode() }, "Relier à un PC par un code") : null,
        a.liaisonDAvant?.() ? h("button", { class: "j-action discret", onclick: () => a.revenirALaLiaisonDAvant() }, "Revenir à la liaison par Tailscale") : null,
        h("button", { class: "j-action discret", onclick: () => a.ouvrirReglagesAssistant() }, "Assistant par défaut du téléphone"),
        h("button", { class: "j-action discret", onclick: () => a.ouvrirReglagesSurimpression() }, "Ouvrir Hermes par-dessus les autres applications"),
        h("button", { class: "j-action discret", onclick: () => a.ouvrirReglagesBatterie() }, "Exclure des économies de batterie"))
        : apk ? h("section", {}, h("p", { class: "j-ligne" }, "Mot d'éveil, assistant et écoute en arrière-plan : dans l'application Android."),
          h("a", { class: "j-action discret", href: "./jarvis.apk", download: "jarvis.apk" }, "Télécharger l'application")) : null,
      entreesCarnet("Rappels et minuteurs", c?.rappels ?? [], (e) => `${quand(e.echeance)} · ${e.texte}${e.repete ? ` · ${RYTHMES[e.repete] ?? e.repete}` : ""}`),
      entreesCarnet("Agenda", (c?.agenda ?? []).filter((/** @type {any} */ e) => e.debut > Date.now() / 1000 - 86400),
        (e) => `${quand(e.debut)} · ${e.titre}`),
      entreesCarnet("Liste de courses", c?.listes?.courses ?? [], (e) => e.texte),
      entreesCarnet("Notes", c?.notes ?? [], (e) => e.texte),
      entreesCarnet("Ce que Hermes retient", c?.souvenirs ?? [], (e) => e.texte),
      ctx.pc ? null : h("section", {}, h("h3", {}, "Cet appareil"),
        h("button", { class: "j-action discret", onclick: ctx.essayer }, "Essayer ce téléphone"),
        h("button", { class: "j-action discret", onclick: () => void ctx.oublier() }, "Désapparier ce téléphone")),
      h("section", {}, h("h3", {}, "Système"), h("p", { class: "j-ligne" }, telModele || "aucun modèle chargé"),
        h("p", { class: "j-ligne" }, telVram))];
    options.replaceChildren(...blocs.filter((b) => b !== null));
  }

  // ── L'historique d'avant : relu au serveur, jamais gardé sur le téléphone ────

  async function restaurer() {
    const session = memoire.session();
    if (!session || !permis("chat")) return;
    const r = await api.json(`${V1}/conversation/${encodeURIComponent(session)}`).catch(() => null);
    const messages = (r?.messages ?? []).slice(-24);
    for (const m of messages) {
      archiver(m.role === "user" ? h("article", { class: "m moi", translate: "no" }, String(m.content ?? ""))
        : h("article", { class: "m hermes" }, h("div", { class: "j-corps", translate: "no" }, texteRiche(String(m.content ?? "")))));
    }
  }

  let modelesLusA = 0;

  // ── Le travail en cours et les accords ─────────────────────────────────

  async function releverTravail() {
    const [vue, attente] = await Promise.all([
      permis("runtime_read") ? api.json(`${V1}/cockpit/overview?recentes=0`).catch(() => null) : null,
      permis("approvals") ? releverAttente(api).catch(() => null) : null,
    ]);
    // Un seul compte, écrit en toutes lettres : deux pastilles voisines, « 3 » et « 2 », disaient deux fois les mêmes travaux (2026-12-31).
    const enAttente = attente?.compte ?? 0;
    gardeSeule = !attente?.lignes.some((l) => l.urgence !== "plus_tard" && l.vue !== "governance");
    boutonAccords.querySelector(".j-lib")?.replaceChildren(enAttente ? `${enAttente} à décider` : "Garde");
    boutonAccords.setAttribute("aria-label", enAttente ? pluriel(enAttente, "décision attendue", "décisions attendues") : "Garde");
    boutonAccords.classList.toggle("alerte", enAttente > 0);
    const actives = vue?.travail?.actives ?? [];
    vivante.mission(actives.length ? (actives[0].progression?.pct ?? 0) / 100 : null);
    taches.toggleAttribute("hidden", !actives.length);
    taches.replaceChildren(...actives.slice(0, 2).map((/** @type {any} */ x) => h("button", { class: "j-tache",
      onclick: () => ctx.ouvrirCockpit("execution", String(x.mission_id || x.id || "")) },
    h("span", { class: "j-tache-titre" }, titreLisible(x.titre || x.id)), pastille(x.phase || x.statut))));
  }

  let minuteur = /** @type {ReturnType<typeof setTimeout> | null} */ (null);
  const releverBientot = () => {
    if (minuteur) return;
    minuteur = setTimeout(() => { minuteur = null; void releverTravail(); }, 700);
  };

  // Écran fermé, micro coupé. Dans l'application Android, l'écoute continue, et la coquille la tient en vie (D26).
  let rouvrir = false;
  const surVisibilite = () => {
    if (android()?.ecouteDeFond()) return;
    if (document.hidden) {
      rouvrir = !!j.direct;
      j.fermerDirect();
    } else if (rouvrir) {
      rouvrir = false;
      void j.basculerDirect();
    }
  };
  document.addEventListener("visibilitychange", surVisibilite);

  // La coquille appelle ceci : mot d'éveil, appui long, lien partagé vers Jarvis.
  const pontNatif = /** @type {any} */ (window);
  pontNatif.hermesJarvis = {
    ecouter: () => { if (!j.direct) void j.basculerDirect(); },
    arreter: () => j.fermerDirect(),
    // Le bouton des écouteurs ou du volant : il interrompt Jarvis s'il parle, sinon il ouvre ou ferme le micro.
    bouton: () => { if (j.direct && ecran.classList.contains("occupe")) j.interrompre(); else void j.basculerDirect(); },
    /** @param {string} texte */
    partager: async (/** @type {string} */ texte) => {
      const url = texte.match(/https?:\/\/\S+/)?.[0];
      if (url) poserCarte(fabriquer({ genre: "lien", titre: "Lien partagé", lignes: [url], actions: [
        { libelle: "Lire ici", genre: "lire", url, id: "" }, { libelle: "Résumer", genre: "dire", texte: `Lis cette page et résume-la en cinq phrases : ${url}` },
        { libelle: "Garder en note", genre: "dire", texte: `Note ce lien, à lire plus tard : ${url}` },
        ...(VIDEOS.test(url) ? [{ libelle: "Décortiquer au Studio", genre: "decortiquer", url }] : []),
        { libelle: "Ouvrir", genre: "ouvrir", url, id: "" }, { libelle: "Sur le PC", genre: "pc", url, id: "" }] }));
      else if (texte.trim()) void j.traiter(texte.trim());
    },
    // L'image attend dans la coquille : rien ne part vers le PC avant que l'opérateur ait choisi.
    imagePartagee: () => {
      const image = String(android()?.prendreImage?.() ?? "");
      if (image.startsWith("data:image/")) poserCarte(fabriquer({ genre: "texte", titre: "Image partagée", lignes: ["Elle n'est pas encore envoyée."], actions: [
        { libelle: "La montrer à Hermes", genre: "regarder", image }, { libelle: "Laisser", genre: "ecarter" }] }));
      else if (image) poserCarte(fabriquer({ genre: "texte", titre: "Image illisible", lignes: ["Cette application n'a pas laissé lire son image. Enregistre-la, puis partage-la depuis la galerie."] }));
    },
  };
  const partage = new URLSearchParams(location.search);
  const partagé = partage.get("partage") || partage.get("texte") || partage.get("lien");
  if (partagé) {
    history.replaceState(null, "", location.pathname);
    void pontNatif.hermesJarvis.partager(partagé);
  }

  if (partage.has("image")) {
    history.replaceState(null, "", location.pathname);
    pontNatif.hermesJarvis.imagePartagee();
  }

  if (partage.has("ecoute")) {
    history.replaceState(null, "", location.pathname);
    pontNatif.hermesJarvis.ecouter();
  }

  j.aff.etat(repos, "repos");
  const donnerAuPc = async () => {
    const faits = await vider(api);
    if (faits.length) poserCarte(fabriquer({ genre: "note", titre: faits.length > 1 ? `${faits.length} phrases données au PC` : "Donné au PC",
      lignes: faits.map((f) => `${f.texte} : ${f.dit}`) }));
  };
  const auRetour = () => void donnerAuPc();
  addEventListener("online", auRetour);
  auRetour();
  // Le PC dit s'il porte la conversation directe : le bon geste s'affiche avant le premier toucher.
  if (permis("chat")) {
    void api.json(`${V1}/voice/state`).then((v) => { if (v.conversation_directe === false) passerEnVoixSimple(); }).catch(() => {});
  }
  void restaurer();
  void releverTravail();

  return {
    /** @param {any} evt */
    surEvenement(evt) {
      const type = String(evt.type || "");
      if (/^(mission|execution|factory|approval|security\.validation|validation|jarvis\.tache)\./.test(type)) {
        releverBientot();
        // `mission.completed` seul ne prouve rien : `mission.unverified` le suit quand le workspace n'a pas changé.
        vivante.evenement(/^(execution\.failed|mission\.failed|mission\.unverified|jarvis\.tache\.echouee)$/.test(type) ? "echec"
          : /^(execution\.completed|jarvis\.tache\.terminee)$/.test(type) ? "fin" : "vie");
      }
    },
    /** @param {any} x */
    surMetriques(x) {
      const g = x?.gpu;
      vivante.charge(g?.load_pct);
      // La trame ne connaît que le port principal : pendant une session vocale, elle dirait « aucun modèle » (audit A20).
      if (permis("runtime_read") && Date.now() - modelesLusA > 15_000) {
        modelesLusA = Date.now();
        void api.json(`${V1}/runtime/resources/loaded-models`).then((r) => {
          telModele = (r.models ?? []).map((/** @type {any} */ m) => nomModele(m.name)).join(", ");
        }).catch(() => {});
      }
      if (g) telVram = `VRAM ${gio(g.vram_used_gb ?? 0)}/${gio(g.vram_total_gb || 17.16)} Gio${g.temp_c != null ? ` · ${Math.round(g.temp_c)} °C` : ""}`;
    },
    /** @param {string} _nom */
    surTheme(_nom) {},
    surConnexion() { void releverTravail(); },
    taire() { j.taire(); },
    liberer() {
      document.removeEventListener("visibilitychange", surVisibilite);
      removeEventListener("online", auRetour);
      if (voiture.parentNode) conduire(false);
      j.fermerDirect();
      j.interrompre();
      vivante.detruire();
      anneaux.detruire();
      delete pontNatif.hermesJarvis;
      if (minuteur) clearTimeout(minuteur);
      if (veille) clearTimeout(veille);
      if (decompte) clearInterval(decompte);
      if (effacer) clearTimeout(effacer);
    },
  };
}
