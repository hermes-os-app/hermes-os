// @ts-check
/**
 * La figure de Jarvis : la Nuée, Hermès en braises (validée par l'opérateur le 2026-12-24, à la place du mécanisme HUD). Le téléphone,
 * le fond du chat et l'opérateur du Foyer chargent ce même module. La simulation et three.js sont dans `nuee.js`, un paquet produit par
 * `frontend/src/components/nuee3d/construire.sh`, demandé seulement quand la carte sait le dessiner.
 *
 * La figure ne décide rien et n'invente rien : elle reçoit une activité, un avancement, la charge de la carte, et lit à chaque
 * image l'audio réellement entendu. Le bronze veut dire « vérifié » : il ne se montre que sur demande explicite, jamais sur une simple fin.
 */

/** Sans charge de la carte ni événement pendant ce temps, une mission est dite bloquée. Une étape lente fait encore travailler le GPU. */
const CALME_MAX_S = 90;
const PANNE_S = 4.3, FIN_S = 5;
/** Le temps qu'une forme met à se poser : figée plus tôt, elle resterait un nuage. */
const POSE_S = 5;

/** L'activité annoncée par la conversation, en état de la figure. Tout ce qui n'est pas nommé ici est une réflexion. */
const ETATS = /** @type {Record<string, string>} */ ({
  repos: "repos", interrompu: "repos", ecoute: "ecoute", parole: "parle", accord: "accord",
  erreur: "echec", refuse: "echec", recherche: "web", vision: "web",
});

/**
 * L'état voulu. La conversation passe devant : au repos seulement, la figure montre le travail de fond.
 * @param {{ activite: string, mission: number | null, calme: number, panne: boolean }} o
 */
export function etatVoulu(o) {
  const base = ETATS[o.activite] ?? "pense";
  if (base !== "repos" && base !== "ecoute") return base;
  if (o.panne) return "echec";
  if (o.mission !== null) return o.calme > CALME_MAX_S ? "bloquee" : "mission";
  return base;
}

/** Ce que chaque état devient en braises. */
const FORMES = /** @type {Record<string, string>} */ ({
  repos: "repos", ecoute: "ecoute", accord: "ecoute", parle: "parle", pense: "reflechit", web: "cherche", mission: "forge", bloquee: "reflechit", echec: "alerte",
});
/** Au milieu d'une réflexion, l'activité dit parfois mieux ce que font les mains. */
const GESTES = /** @type {Record<string, string>} */ ({ lecture: "lit", memoire: "lit", ecriture_fichier: "forge", execution: "forge", suppression: "forge", redaction: "parle" });

/** La forme à prendre pour un état voulu et une activité. @param {string} voulu @param {string} activite */
export const formeDe = (voulu, activite) => (voulu === "pense" ? GESTES[activite] : undefined) ?? FORMES[voulu] ?? "reflechit";

/**
 * @param {HTMLElement} hote
 * @param {() => { graves: number, medium: number, aigus: number, parle: boolean }} niveau
 * @param {() => void} [surRepli] appelé si la Nuée ne peut pas se dessiner
 * @param {{ cote?: number, px?: number, bloom?: boolean, repos?: number, actif?: number, gel?: () => boolean }} [reglages] pour une place plus petite que celle
 *   de Jarvis : braises par côté, pixels par point, halo, images par seconde au repos et au travail, et `gel` qui la fige (elle finit d'abord de changer de forme)
 */
export function figure(hote, niveau, surRepli, reglages = {}) {
  const toile = document.createElement("canvas");
  toile.className = "j-toile";
  toile.setAttribute("aria-hidden", "true");
  toile.style.cssText = "position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);pointer-events:none";
  if (getComputedStyle(hote).position === "static") hote.style.position = "relative";
  hote.append(toile);
  const petit = matchMedia("(pointer:coarse)").matches || innerWidth < 820 || hote.clientWidth < 420;
  const lent = matchMedia("(prefers-reduced-motion: reduce)").matches ? .35 : 1;
  /** @type {any} */ let n = null;
  /** @type {(() => void)[]} */ const arrets = [];
  let mort = false, activite = "repos", force = /** @type {string | null} */ (null), mission = /** @type {number | null} */ (null);
  let charge = /** @type {number | null} */ (null), calme = 0, t = 0, fin = -1, panne = -1, px = 1, lents = 0, vus = 0, voulue = reglages.actif ?? 60, pose = 0, teinte = "", vuTeinte = 0;

  const accent = () => { const c = getComputedStyle(hote); return ["--ember", "--hermes-sodium"].map((v) => c.getPropertyValue(v).trim()).find((v) => /^(#|rgb)/.test(v)) || "#e68e0d"; };
  const forme = () => {
    if (force) return force;
    if (t < fin && activite === "repos") return "verifie";
    return formeDe(etatVoulu({ activite, mission, calme, panne: t < panne }), activite);
  };
  const muette = () => { toile.remove(); hote.classList.add("sans-gl"); surRepli?.(); };

  import("./nuee.js").then(async ({ nuee, cadence, prepare, reglage, cadre, carte, TETE }) => {
    if (mort) return;
    const c = carte();
    // Calculée par le processeur, elle tomberait à 7 images par seconde : l'hôte garde son repli.
    if (!c || c.logiciel) return muette();
    const r = { ...reglage(petit, false), ...reglages };
    px = r.px;
    const x = await nuee(toile, TETE, { cote: r.cote, bloom: r.bloom, accent: accent() });
    if (mort) return x.detruire();
    n = x;
    const taille = () => {
      const [L, H] = cadre(hote.clientWidth, hote.clientHeight);
      if (!L || !H) return;
      toile.style.width = `${L}px`; toile.style.height = `${H}px`;
      n.taille(L, H, Math.min(px, 1400 / Math.max(L, H)));
    };
    taille();
    const o = new ResizeObserver(taille);
    o.observe(hote);
    arrets.push(() => o.disconnect());
    let visible = true;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; });
    io.observe(hote);
    arrets.push(() => io.disconnect());
    const perdue = (/** @type {Event} */ e) => { e.preventDefault(); if (mort) return; arrets.splice(0).forEach((f) => f()); n = null; muette(); };
    toile.addEventListener("webglcontextlost", perdue);
    arrets.push(() => toile.removeEventListener("webglcontextlost", perdue));
    arrets.push(cadence((/** @type {number} */ dt, /** @type {boolean} */ retard) => {
      if (!visible || !n) return;
      t += dt;
      calme = charge === null || charge >= 5 ? 0 : calme + dt;
      const e = forme();
      if (e !== n.etat()) { n.poser(e); pose = t; }
      if (t - pose > POSE_S && reglages.gel?.()) return;
      const v = niveau?.();
      n.son(v && activite === "parole" ? (v.parle ? Math.min(1, v.graves * .5 + v.medium * .7 + v.aigus * .2) : 0) : null);
      // Une figure qui reste affichée suit le thème de la machine quand il change.
      if (t - vuTeinte > 3) { vuTeinte = t; const a = accent(); if (a !== teinte) n.accent(teinte = a); }
      n.pas(dt * lent);
      // Un appareil qui ne suit pas perd d'abord des pixels, puis la moitié des images ; jamais la forme.
      if (e === "repos") return;
      vus++; if (retard) lents++;
      if (vus < 180) return;
      if (lents > 60) { if (px > 1) { px = 1; taille(); } else voulue = 30; }
      vus = lents = 0;
    }, () => (!n || n.etat() === "repos" ? reglages.repos ?? 30 : voulue)));
    arrets.push(prepare(n, () => !!n && n.etat() === "repos"));
  }).catch((e) => { console.error("La Nuée ne se charge pas :", e); if (!mort) muette(); });

  return {
    /** @param {string} a */
    poser(a) { activite = a; n?.accent(accent()); },
    /** Impose une forme (l'opérateur du Foyer a ses propres états) ; `null` rend la main à l'activité. @param {string | null} e */
    imposer(e) { force = e; },
    /** @param {number | null} p avancement réel, 0 à 1 */
    mission(p) { mission = p; },
    /** @param {number | null | undefined} pct */
    charge(pct) { charge = pct ?? null; },
    /** `fin` clôt un échec affiché ; seul `verifie` montre le bronze. @param {string} nature */
    evenement(nature) {
      calme = 0;
      if (nature === "echec") { panne = t + PANNE_S; fin = -1; }
      else if (nature === "fin") panne = -1;
      else if (nature === "verifie") { fin = t + FIN_S; panne = -1; }
    },
    detruire() { mort = true; arrets.splice(0).forEach((f) => f()); n?.detruire(); n = null; toile.remove(); },
  };
}
