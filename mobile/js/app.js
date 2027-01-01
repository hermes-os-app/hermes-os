// @ts-check
/**
 * Hermes Mobile — la voix de Hermes dans la poche, et la porte vers Hermes OS.
 *
 * Deux écrans seulement : la voix (`vue-jarvis.js`) et le vrai Hermes OS, celui du PC (`ouvrirCockpit`). Une console par
 * onglets, plus ancienne, a vécu ici comme accès de secours : le bouclier y menait encore quand tout le reste avait changé
 * (retirée le 2026-12-31). Ne pas en refaire une : ce qui manque au téléphone s'ajoute à Hermes OS.
 *
 * Tout texte venu du serveur passe par `textContent` : un titre de mission
 * est écrit par un modèle, il n'entre jamais dans le DOM comme du HTML.
 */
import { client as fabriquerClient, codeDuFragment, ErreurHermes, fluxEvenements, magasin, V1, V1_WS, vueDuFragment }
  from "./noyau.js";
import { montrerJarvis } from "./vue-jarvis.js";
import { suivreTheme } from "./theme.js";
import { h } from "./rendu.js";
import { releverAttente } from "./vue-accords.js";
import { montrerAcces } from "./vue-acces.js";
import { montrerFoyer } from "./vue-foyer.js";
import { montrerEssais, notificationTouchee } from "./vue-essais.js";
import { avertir } from "./version.js";
import { creerTraducteur, traduirePage } from "./langue.js";

const PC = new URLSearchParams(location.search).has("pc");

/** La langue choisie dans Hermes OS s'il s'est ouvert dans ce navigateur, sinon celle du téléphone. */
function enAnglais() {
  try {
    const choix = JSON.parse(localStorage.getItem("hermes.preferences") ?? "{}").langue;
    if (choix === "fr" || choix === "en") return choix === "en";
  } catch { /* réglage illisible : la langue du téléphone */ }
  return !/^fr\b/i.test(navigator.language || "fr");
}
// Le français reste écrit dans les écrans, et se traduit en s'affichant, comme dans Hermes OS (2027-01-01).
const ANGLAIS = enAnglais() ? (await import("./anglais.js")).default : null;
if (ANGLAIS) traduirePage(document.body, ANGLAIS, "en");
const dire = ANGLAIS ? creerTraducteur(ANGLAIS) : (/** @type {string} */ t) => t;

const m = magasin(localStorage);
const api = fabriquerClient({ magasin: m, surRevocation: () => demarrer() });

// ── DOM ─────────────────────────────────────────────────────────────────

const $ = (/** @type {string} */ s) => /** @type {HTMLElement} */ (document.querySelector(s));

/** @param {unknown} e */
function texteErreur(e) {
  if (e instanceof ErreurHermes && e.statut === 403) {
    return "Cet appareil n'y a pas accès. Sur le PC : Garde, « Clés, accès et téléphones ».";
  }
  return e instanceof Error ? e.message : String(e);
}

// ── État partagé ────────────────────────────────────────────────────────

/** `redessiner` : l'écran posé à la place de la voix, qui se relit au retour au premier plan et du réseau.
 * @type {{ portees: string[], nom: string, redessiner: (() => void) | null, flux: ReturnType<typeof fluxEvenements> | null }} */
const etat = { portees: [], nom: "", redessiner: null, flux: null };
// L'ancienne console s'y souvenait d'elle-même.
localStorage.removeItem("hermes.mobile.mode");

const complet = () => etat.portees.includes("complet");
const permise = (/** @type {string} */ p) => etat.portees.includes(p);

/** @type {ReturnType<typeof montrerJarvis> | null} */
let jarvisApi = null;

/** L'écran de Hermes OS qui répond à ce qu'annoncent les notifications et le widget. */
const ECRANS = /** @type {Record<string, string>} */ ({ accueil: "dashboard", accords: "governance", missions: "factory", atelier: "factory",
  bancs: "bancs", studio: "studio", assistant: "conversation", runtime: "system" });

/** Ouvert depuis le chat du Cockpit (`mode-jarvis.tsx`) : le retour y ramène, et c'est lui qui apparie ce PC. */
const versLeChat = () => { location.href = "/dashboard?vue=conversation"; };
if (PC) {
  document.documentElement.classList.add("pc");
  addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const feuille = document.querySelector(".j-feuille:not([hidden])");
    if (feuille) feuille.setAttribute("hidden", ""); else versLeChat();
  });
}

// ── Appariement ─────────────────────────────────────────────────────────

/** Le QR lu dans l'application Android : le code est déjà là, il n'y a rien à recopier ni à toucher. */
async function relierDepuisLeQr() {
  const pont = /** @type {any} */ (window).HermesAndroid;
  const code = codeDuFragment(location.hash);
  if (!code || !pont?.identiteLiaison?.()) return false;
  $("#app").replaceChildren(h("main", { class: "appariement" }, h("h1", {}, "Hermes OS"), h("p", { class: "doux" }, "Je relie ce téléphone à ton PC…")));
  try {
    await api.apparier(code, pont.nomDuTelephone?.() || "Android");
  } catch (e) {
    ecranAppariement(`${texteErreur(e)} Affiche un nouveau QR sur le PC et scanne-le.`);
    return true;
  }
  history.replaceState(null, "", location.pathname);
  return false;
}

function ecranAppariement(/** @type {string} */ erreur = "") {
  if (PC) return versLeChat();
  const code = codeDuFragment(location.hash);
  const champCode = h("input", { id: "code", value: code, placeholder: "CODE", autocomplete: "off",
    autocapitalize: "characters", maxlength: "12", inputmode: "text" });
  const champNom = h("input", { id: "nom", placeholder: "Nom de l'appareil",
    value: /Android/.test(navigator.userAgent) ? "Android" : "Téléphone" });
  const message = h("p", { class: "erreur" }, erreur);
  const bouton = h("button", { class: "principal", onclick: async () => {
    message.textContent = "";
    try {
      await api.apparier(/** @type {HTMLInputElement} */ (champCode).value.trim(),
        /** @type {HTMLInputElement} */ (champNom).value.trim());
      history.replaceState(null, "", location.pathname);
      demarrer();
    } catch (e) {
      message.textContent = texteErreur(e);
    }
  } }, "Apparier");
  $("#app").replaceChildren(h("main", { class: "appariement" },
    h("h1", {}, "Hermes"),
    h("p", { class: "doux" }, "Sur le PC : Garde, « Clés, accès et téléphones », « Apparier par une adresse ». "
      + "Scanne le QR, ou recopie le code."),
    h("label", {}, "Code", champCode),
    h("label", {}, "Appareil", champNom),
    bouton, message));
  if (code) /** @type {HTMLInputElement} */ (champNom).focus();
}

// ── Les écrans ──────────────────────────────────────────────────────────

/** Rend `true` quand la voix est à l'écran : appareil reconnu, et pas le téléphone d'un proche. */
async function demarrer() {
  etat.flux?.fermer();
  etat.flux = null;
  quitterLaVoix();
  if (await relierDepuisLeQr()) return false;
  if (!m.identifiants()) { ecranAppariement(); return false; }
  let moi;
  try {
    moi = await api.json(`${V1}/mobile/me`);
  } catch (e) {
    if (e instanceof ErreurHermes && e.statut === 401) { ecranAppariement(texteErreur(e)); return false; }
    // Hors ligne au lancement : la coquille s'affiche, le flux réessaiera.
    moi = null;
  }
  if (moi) {
    etat.portees = moi.device.portees;
    etat.nom = moi.device.nom;
    // L'accès complet se donne après l'appariement : sans le retenir, une ouverture hors réseau le croyait absent.
    const qui = m.identifiants();
    if (qui) m.poser({ ...qui, scopes: etat.portees });
    void theme.relever();
  } else {
    etat.portees = m.identifiants()?.scopes ?? [];
  }

  // Le téléphone d'un proche : une seule page, sans la voix ni Hermes OS, dont toutes les routes lui sont fermées.
  if (etat.portees.includes("foyer")) { montrerFoyer($("#app"), { api, nom: etat.nom, signaler }); return false; }

  jarvisApi = montrerJarvis($("#app"), { api, memoire: m, portees: etat.portees, pc: PC, ouvrirCockpit, signaler, essayer, oublier });

  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  etat.flux = etat.portees.includes("runtime_read") ? fluxEvenements({
    url: `${proto}//${location.host}${V1_WS}/ws`,
    jeton: api.jeton,
    surEvenement: surEvenement,
    surConnexion: () => { etat.redessiner?.(); jarvisApi?.surConnexion(); },
    surEtat: (e) => {
      const el = document.getElementById("connexion");
      if (!el) return;
      el.className = `connexion ${e}`;
      el.textContent = { connecte: "connecté", reconnexion: "reconnexion…", "hors-ligne": "hors ligne" }[e];
    },
  }) : null;
  return true;
}

function quitterLaVoix() {
  jarvisApi?.liberer();
  jarvisApi = null;
  etat.redessiner = null;
}

/** Un écran à la place de la voix. @param {(c: HTMLElement) => unknown} dessiner */
function poser(dessiner) {
  quitterLaVoix();
  const c = h("section", { class: "ecran" });
  $("#app").replaceChildren(c);
  scrollTo(0, 0);
  etat.redessiner = () => void Promise.resolve(dessiner(c)).catch((e) => signaler(texteErreur(e)));
  etat.redessiner();
}

const retour = () => h("button", { class: "discret retour", onclick: () => void demarrer() }, "‹ Hermes");

function essayer() { poser((c) => montrerEssais(c, { api, retour })); }

async function oublier() {
  if (!confirm(dire("Désapparier ce téléphone ? Il faudra un nouveau QR."))) return;
  await api.json(`${V1}/mobile/revoke`, { method: "POST", json: {} }).catch(() => {});
  m.poser(null);
  void demarrer();
}

/**
 * Le mode complet, dans la page : un autre onglet, c'était les barres de Chrome, même depuis l'application installée.
 * @param {string} url
 */
function montrerCockpit(url) {
  document.querySelector(".cockpit-plein")?.remove();
  const cadre = document.createElement("iframe");
  cadre.className = "cockpit-plein";
  cadre.src = url;
  cadre.allow = "microphone; clipboard-write; fullscreen";
  cadre.title = "Hermes OS";
  document.body.append(cadre);
  history.pushState({ cockpit: true }, "");
  addEventListener("popstate", () => {
    cadre.remove();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }, { once: true });
}

/**
 * Le vrai Hermes OS (porte complète, `backend/mobile/porte_complete.py`) : un billet d'une minute, échangé là-bas contre une session.
 * @param {string} [vue] l'écran à ouvrir, sinon le Foyer @param {string} [cible] ce qu'il doit montrer
 */
async function ouvrirCockpit(vue = "", cible = "") {
  if (PC) return versLeChat();
  if (!complet()) return demanderLAcces(vue, cible);
  const android = /** @type {any} */ (window).HermesAndroid;
  // Seul un geste de l'utilisateur l'obtient, avant toute attente. Installée, l'application n'a déjà plus de barres.
  if (!android && !matchMedia("(display-mode: standalone)").matches) {
    document.documentElement.requestFullscreen?.().catch(() => {});
  }
  try {
    const billet = await api.json(`${V1}/mobile/os/ticket`, { method: "POST" });
    const url = billet.url + (vue ? `&vue=${encodeURIComponent(vue)}` : "") + (cible ? `&cible=${encodeURIComponent(cible)}` : "");
    // Une autre origine (port 8443). Dans la coquille Android, la navigation passe par le contrôle d'origine de
    // `MainActivity`, qui l'ouvre dans son `WebView` sans pont : une `iframe` hériterait de `HermesAndroid`.
    if (android) location.href = url;
    else montrerCockpit(url);
  } catch (e) {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    signaler(`Hermes OS ne s'ouvre pas : ${texteErreur(e)}`);
  }
}

/** Sans l'accès complet, un seul écran : comment le donner. Il s'ouvre tout seul dès que c'est fait sur le PC. */
function demanderLAcces(/** @type {string} */ vue, /** @type {string} */ cible) {
  poser((c) => montrerAcces(c, { api, retour, signaler, accords: permise("approvals"), redessiner: () => etat.redessiner?.(),
    vivant: () => c.isConnected,
    accorde: async (portees) => { etat.portees = portees; if (await demarrer()) void ouvrirCockpit(vue, cible); } }));
}

/** L'écran annoncé par une notification ou le widget. @param {string} vue */
function viser(vue) {
  if (etat.portees.includes("foyer")) return;
  if (vue === "essais") { notificationTouchee(); return essayer(); }
  if (vue && vue !== "jarvis") void ouvrirCockpit(ECRANS[vue] ?? "");
}

/** @param {any} evt */
function surEvenement(evt) {
  const type = String(evt.type || "");
  if (type === "system.metrics") return jarvisApi?.surMetriques(evt.payload);
  if (type === "chat.token" || type === "stream.dropped") return;
  jarvisApi?.surEvenement(evt);
  if (/^(approval|security\.validation|validation)\./.test(type) && !jarvisApi) etat.redessiner?.();
  if (/^(approval\.requested|security\.validation\.requested|validation\.request)$/.test(type)) {
    signaler("Aegis demande un accord", "governance");
  }
  if (/^mission\.(completed|cancelled)$|^execution\.failed$|^benchmark\.(completed|failed)$/.test(type)) {
    signaler({ "mission.completed": "Une mission est terminée", "mission.cancelled": "Une mission est annulée",
      "execution.failed": "Une étape a échoué", "benchmark.completed": "Un banc d'essai est terminé",
      "benchmark.failed": "Un banc d'essai a échoué" }[type] ?? type);
  }
}

/** Un bandeau bref ; la notification système est un chantier séparé (§14). @param {string} texte @param {string} [vue] l'écran de Hermes OS qu'il ouvre */
function signaler(texte, vue = "") {
  const b = h("button", { class: "bandeau", onclick: () => { b.remove(); if (vue) void ouvrirCockpit(vue); } }, texte);
  document.body.append(b);
  setTimeout(() => b.remove(), 6000);
  navigator.vibrate?.(60);
}

// ── Cycle de vie ────────────────────────────────────────────────────────

/** Une touche sur le widget, application déjà ouverte. */
/** @type {any} */ (window).hermesVue = viser;

/** Le widget de l'écran d'accueil ne parle pas au PC : la page lui laisse ce qu'elle vient de voir. */
async function nourrirLeWidget() {
  const pont = /** @type {any} */ (window).HermesAndroid;
  if (!pont?.widget || !m.identifiants() || etat.portees.includes("foyer")) return;
  const [attente, foyer] = await Promise.all([permise("approvals") ? releverAttente(api).catch(() => null) : null,
    permise("chat") ? api.json(`${V1}/quotidien/foyer`).catch(() => null) : null]);
  if (!attente && !foyer) return; // PC éteint : ce qu'on savait reste affiché, avec son heure
  const courses = /** @type {any[]} */ (foyer?.rayons ?? []).flatMap((r) => r.articles).filter((a) => !a.fait).map((a) => String(a.texte));
  pont.widget(JSON.stringify({ le: Date.now(), decisions: attente?.compte ?? 0, courses: courses.slice(0, 6), reste: Math.max(0, courses.length - 6) }));
}
setTimeout(() => void nourrirLeWidget(), 4000);
setTimeout(() => void avertir(/** @type {any} */ (window).HermesAndroid), 3000);
setInterval(() => { if (document.visibilityState === "visible") void nourrirLeWidget(); }, 120_000);

// Retour au premier plan, réseau revenu : le flux n'attend pas son délai.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    void nourrirLeWidget();
    etat.flux?.relancer();
    etat.redessiner?.();
    // Pastille sur l'icône (sw.js, évènement `push`) : ce qu'elle annonçait
    // est sous les yeux, elle n'a plus de raison d'être.
    navigator.clearAppBadge?.().catch(() => {});
  } else jarvisApi?.taire();
});
addEventListener("online", () => { etat.flux?.relancer(); etat.redessiner?.(); });

if ("serviceWorker" in navigator && !PC) {
  navigator.serviceWorker.register("/mobile/sw.js", { scope: "/mobile/" }).catch(() => {});
  // Notification cliquée (backend/mobile/notifications.py) : ouvrir l'écran
  // qu'elle annonce plutôt que de laisser l'appli sur ce qu'elle montrait.
  navigator.serviceWorker.addEventListener("message", (e) => {
    if (e.data?.type !== "hermes.notification") return;
    viser(e.data.vue);
  });
}

// Le thème Omarchy actif, posé sur `:root` : tous les écrans en héritent,
// `suivreTheme` ne sachant rien de l'écran affiché. Lancé une fois ici
// (palette gardée appliquée tout de suite), relevé une seconde fois dans
// `demarrer()` une fois apparié — le premier relevé, avant tout jeton,
// échoue silencieusement et attendrait sinon son prochain tour (20 s).
const theme = suivreTheme(api, (nom) => jarvisApi?.surTheme(nom));

const annoncee = PC ? "" : vueDuFragment(location.hash);
if (annoncee) history.replaceState(null, "", location.pathname);
void demarrer().then((pret) => { if (pret && annoncee) viser(annoncee); });
