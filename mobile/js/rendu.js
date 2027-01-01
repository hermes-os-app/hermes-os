// @ts-check
/**
 * Fabriquer du DOM sans jamais injecter de HTML.
 *
 * Les réponses de Hermes sont écrites par un modèle, les titres de mission
 * aussi : rien de ce qu'ils contiennent n'entre dans la page comme du
 * balisage. `texteRiche` reconnaît un Markdown minimal (paragraphes, listes,
 * blocs de code, `code`, **gras**, liens http(s)) et le construit nœud par
 * nœud ; tout le reste reste du texte.
 */

/**
 * @param {string} tag
 * @param {Record<string, any>} [attrs]
 * @param {...(Node | string | null | undefined | false)} enfants
 * @returns {HTMLElement}
 */
export function h(tag, attrs = {}, ...enfants) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, String(v));
  }
  for (const e of enfants) {
    if (e === null || e === undefined || e === false) continue;
    el.append(typeof e === "string" ? document.createTextNode(e) : e);
  }
  return el;
}

/** Les morceaux d'une ligne : `code`, **gras**, liens. @param {string} ligne */
export function enLigne(ligne) {
  /** @type {(Node | string)[]} */
  const sortie = [];
  const motif = /(`[^`]+`)|(\*\*[^*]+\*\*)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;
  let dernier = 0;
  for (const m of ligne.matchAll(motif)) {
    if (m.index > dernier) sortie.push(ligne.slice(dernier, m.index));
    if (m[1]) sortie.push(h("code", {}, m[1].slice(1, -1)));
    else if (m[2]) sortie.push(h("strong", {}, m[2].slice(2, -2)));
    else if (m[3]) sortie.push(h("a", { href: m[3], target: "_blank", rel: "noopener noreferrer" }, m[3]));
    dernier = m.index + m[0].length;
  }
  if (dernier < ligne.length) sortie.push(ligne.slice(dernier));
  return sortie;
}

/** Un texte de modèle → un fragment de DOM. @param {string} texte */
export function texteRiche(texte) {
  const frag = document.createDocumentFragment();
  const lignes = String(texte ?? "").replace(/\r/g, "").split("\n");
  /** @type {HTMLElement | null} */
  let liste = null;
  /** @type {string[]} */
  let paragraphe = [];
  const fermerParagraphe = () => {
    if (paragraphe.length) frag.append(h("p", {}, ...enLigne(paragraphe.join(" "))));
    paragraphe = [];
  };
  for (let i = 0; i < lignes.length; i++) {
    const l = lignes[i];
    if (l.trimStart().startsWith("```")) {
      fermerParagraphe();
      liste = null;
      /** @type {string[]} */
      const code = [];
      for (i++; i < lignes.length && !lignes[i].trimStart().startsWith("```"); i++) code.push(lignes[i]);
      frag.append(h("pre", {}, h("code", {}, code.join("\n"))));
      continue;
    }
    const puce = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(l);
    if (puce) {
      fermerParagraphe();
      if (!liste) {
        liste = h(/^\s*\d/.test(l) ? "ol" : "ul");
        frag.append(liste);
      }
      liste.append(h("li", {}, ...enLigne(puce[1])));
      continue;
    }
    liste = null;
    const titre = /^#{1,4}\s+(.*)$/.exec(l);
    if (titre) {
      fermerParagraphe();
      frag.append(h("h4", {}, ...enLigne(titre[1])));
      continue;
    }
    if (!l.trim()) fermerParagraphe();
    else paragraphe.push(l.trim());
  }
  fermerParagraphe();
  return frag;
}

/** Les étapes que la Factory met devant le titre d'une mission, avec les mots du Cockpit (`atelier/noms.ts`). */
const ETAPES = /** @type {Record<string, string>} */ ({
  MISSION_PLANNING: "Planification", SPEC_WRITER: "Spécification", TEST_DESIGNER: "Tests d'acceptation",
  FACTORY_BUILDER: "Construction", CODE_REVIEW: "Revue du code", SECURITY_REVIEW: "Revue de sécurité",
  UI_REVIEW: "Revue des écrans", TARGETED_REPAIR: "Réparation", FAILURE_DIAGNOSIS: "Diagnostic", EVIDENCE_AUDIT: "Audit des preuves",
});

/** Un titre d'agent rendu lisible : « Interpreted goal: X. Domain: y » → « X », « [CODE_REVIEW] X » → « Revue du code : X ». */
export function titreLisible(/** @type {string} */ brut) {
  return String(brut || "")
    .replace(/^\[([A-Z][A-Z_]+)\]\s*/, (_, r) => `${ETAPES[r] ?? r.toLowerCase().replace(/_/g, " ")} : `)
    .replace(/^Interpreted goal:\s*/i, "")
    .replace(/\.?\s*Domain:\s*\S*\s*$/i, "")
    .trim();
}

/** Les statuts des routes, en français. */
const STATUTS = /** @type {Record<string, string>} */ ({
  created: "créée", validated: "validée", ready: "prête", running: "en cours", paused: "en pause",
  completed: "terminée", failed: "échouée", cancelled: "annulée", interrompue: "interrompue",
  received: "reçu", analyzing: "analyse", planning: "planification", executing: "en cours",
  validating: "vérification", learning: "apprentissage", pending: "en attente",
  approved: "accordée", rejected: "refusée", active: "actif", inactive: "arrêté",
  activating: "démarrage",
  // Les états d'un travail de l'Atelier (backend/factory/etats.py).
  triaged: "trié", specified: "spécifié", planned: "planifié", building: "en construction",
  verifying: "en vérification", reviewing: "en revue", needs_repair: "en réparation",
  auditing: "en audit", waiting_approval: "accord attendu", blocked: "bloqué",
  // Les phases de la situation du Cockpit (backend/runs/situation.py).
  en_cours: "en cours", planification: "planification", attente_approbation: "accord attendu",
  pause: "en pause", terminee: "terminée", echouee: "échouée", annulee: "annulée",
  preparation: "préparée",
  // Les états de systemd : « deactivating » et « failed » arrivaient tels quels dans la liste des services.
  deactivating: "arrêt", unknown: "inconnu",
});

export function statutFr(/** @type {string} */ s) {
  return STATUTS[String(s || "").toLowerCase()] ?? String(s || "—");
}

/** Le ton d'un statut — des correspondances exactes : « inactive » contient
 *  « active », un motif l'aurait peint comme actif. */
export function tonStatut(/** @type {string} */ s) {
  const k = String(s || "").toLowerCase();
  if (["failed", "cancelled", "rejected", "error", "erreur", "echouee", "annulee"].includes(k)) return "alarme";
  if (["paused", "interrompue", "pending", "pause", "attente_approbation", "waiting_approval", "blocked",
    "needs_repair"].includes(k)) return "or";
  if (["completed", "approved", "done", "terminee"].includes(k)) return "arc";
  if (["running", "executing", "planning", "analyzing", "validating", "learning", "received",
    "active", "activating", "en_cours", "planification", "triaged", "specified", "planned", "building",
    "verifying", "reviewing", "auditing"].includes(k)) return "accent";
  return "neutre";
}

const COURT = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });

/** « il y a 5 min », « hier », « 12 nov. » : une date exacte demande un calcul, l'âge se lit. @param {number} s secondes Unix */
export function ilYA(s, maintenant = Date.now()) {
  const d = maintenant / 1000 - s;
  if (d < 60) return "à l'instant";
  if (d < 3600) return `il y a ${Math.floor(d / 60)} min`;
  if (d < 86400) return `il y a ${Math.floor(d / 3600)} h`;
  if (d < 2 * 86400) return "hier";
  return d < 7 * 86400 ? `il y a ${Math.floor(d / 86400)} jours` : COURT.format(new Date(s * 1000));
}

export function taille(/** @type {number} */ octets) {
  return octets >= 1e6 ? `${(octets / 1e6).toFixed(octets >= 1e7 ? 0 : 1).replace(".", ",")} Mo` : `${Math.max(1, Math.round(octets / 1e3))} ko`;
}

export function pastille(/** @type {string} */ s) {
  return h("span", { class: `pastille ${tonStatut(s)}` }, statutFr(s));
}
