// @ts-check
/**
 * La Couronne : les boutons de l'écran de voix, dessinés dans la matière de la figure (direction choisie par l'opérateur le 2026-12-31).
 *
 * Chaque bouton garde son icône au trait dans la page : c'est elle que lisent les lecteurs d'écran, et elle qui s'affiche si la toile
 * manque. Une seule toile, posée par-dessus sans recevoir le doigt, relit ces traits et les redessine en braises, dans un anneau.
 * Rien n'est décidé ici : la chaleur d'un bouton vient de ses classes (`alerte`, `ouvert`, `coupe`).
 */

/** Les braises au repos n'ont pas besoin de plus : au-delà, la batterie paie un mouvement que l'œil ne voit pas. */
const IMAGES_S = 24;
const ANNEAU = 2.6;

/** `rgb(…)` ou `color(srgb …)`, selon que le thème donne une couleur ou un mélange. @param {string} c @returns {[number, number, number]} */
export function rvb(c) {
  const n = (c.match(/-?[\d.]+(?:e-?\d+)?/g) ?? []).map(Number);
  if (n.length < 3) return [169, 169, 169];
  const k = c.startsWith("color(") ? 255 : 1;
  return [n[0] * k, n[1] * k, n[2] * k];
}

/** Toujours la même poussière pour un même grain : sans hasard gardé, l'anneau grésillerait. */
const grain = (/** @type {number} */ i) => { const q = Math.sin(i * 12.9898) * 43758.5453; return q - Math.floor(q); };

/**
 * Des points à pas égal le long du trait, autour du centre. @param {SVGPathElement} trace @param {number} echelle
 * @returns {{ x: number, y: number, a: number, v: number, r: number, c: number }[]}
 */
export function semer(trace, echelle) {
  const points = [];
  const ns = "http://www.w3.org/2000/svg";
  for (const d of (trace.getAttribute("d") ?? "").split(/(?=M)/)) {
    const p = /** @type {SVGPathElement} */ (document.createElementNS(ns, "path"));
    p.setAttribute("d", d);
    const long = p.getTotalLength(), n = Math.max(1, Math.round(long * echelle / 1.15));
    for (let i = 0; i <= n; i++) {
      const q = p.getPointAtLength(long * i / n), g = grain(points.length + 1);
      points.push({ x: (q.x - 12) * echelle, y: (q.y - 12) * echelle, a: g * 6.283, v: .6 + g, r: .62 + grain(points.length + 77) * .4, c: grain(points.length + 131) });
    }
  }
  return points;
}

/** @param {HTMLElement} ecran l'écran de voix ; ses boutons sont ceux qui portent `j-braise` @param {() => void} [battre] appelé à chaque relevé des places */
export function couronne(ecran, battre = () => {}) {
  const toile = document.createElement("canvas");
  toile.className = "j-couronne";
  toile.setAttribute("aria-hidden", "true");
  const x = toile.getContext?.("2d");
  if (!x) return { detruire() {} };
  const temoin = document.createElement("i");
  temoin.hidden = true;
  ecran.append(toile, temoin);
  ecran.classList.add("braises");
  const calme = matchMedia("(prefers-reduced-motion: reduce)");

  /** @typedef {{ b: HTMLElement, d: string, points: ReturnType<typeof semer>, x: number, y: number, r: number, touche: number }} Bouton */
  /** @type {Bouton[]} */ let boutons = [];
  let L = 0, H = 0, mort = false, derniere = 0, releve = -1e9, demande = 0;
  /** @type {Record<string, [number, number, number]>} */ let teintes = { cendre: [169, 169, 169], braise: [233, 145, 12], or: [245, 158, 11] };

  const relever = () => {
    battre();
    const cadre = ecran.getBoundingClientRect(), dpr = Math.min(3, devicePixelRatio || 1);
    if (cadre.width !== L || cadre.height !== H || toile.width !== Math.round(cadre.width * dpr)) {
      L = cadre.width; H = cadre.height;
      toile.width = Math.round(L * dpr); toile.height = Math.round(H * dpr);
      x.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    const avant = new Map(boutons.map((o) => [o.b, o]));
    boutons = [];
    for (const b of /** @type {NodeListOf<HTMLElement>} */ (ecran.querySelectorAll(".j-braise"))) {
      const trace = /** @type {SVGPathElement | null} */ (b.querySelector(".ic path"));
      const rond = b.querySelector(".j-rond")?.getBoundingClientRect();
      if (!trace || !rond?.width) continue;
      const d = trace.getAttribute("d") ?? "", o = avant.get(b), r = rond.width / 2, memes = o?.d === d && o.r === r;
      boutons.push({ b, d, r, points: memes ? o.points : semer(trace, r / 21), touche: o?.touche ?? -9,
        x: rond.left - cadre.left + r, y: rond.top - cadre.top + r });
    }
    for (const [nom, v] of /** @type {const} */ ([["cendre", "--muted"], ["braise", "--ember"], ["or", "--hermes-gold"]])) {
      temoin.style.color = `var(${v})`;
      teintes[nom] = rvb(getComputedStyle(temoin).color);
    }
  };

  const point = (/** @type {number} */ a, /** @type {number} */ b, /** @type {number} */ r, /** @type {number} */ chaud, /** @type {number} */ opaque,
    /** @type {[number, number, number]} */ vers) => {
    const c = teintes.cendre, k = Math.max(0, Math.min(1, chaud));
    x.globalAlpha = Math.max(0, Math.min(1, opaque));
    x.fillStyle = `rgb(${c[0] + (vers[0] - c[0]) * k | 0},${c[1] + (vers[1] - c[1]) * k | 0},${c[2] + (vers[2] - c[2]) * k | 0})`;
    x.fillRect(a - r, b - r, 2 * r, 2 * r);
  };

  const dessiner = (/** @type {number} */ t, /** @type {number} */ reel) => {
    x.clearRect(0, 0, L, H);
    // Une seule source de chaleur à la fois : la vague passe d'un bouton au suivant, elle ne les allume pas ensemble.
    const front = (t * .22 % 1.6) * (L + 120) - 60;
    for (const o of boutons) {
      const cl = o.b.classList, alerte = cl.contains("alerte"), grand = cl.contains("grand"), ouvert = cl.contains("ouvert"), coupe = cl.contains("coupe");
      const dt = reel - o.touche, eclat = dt < 1.1 ? Math.sin(dt / 1.1 * Math.PI) * (1 - dt / 1.6) : 0;
      const vers = alerte ? teintes.or : teintes.braise, voile = coupe ? .5 : 1;
      const n = Math.round(o.r * (grand ? 3.4 : 2.2));
      for (let i = 0; i < n; i++) {
        const u = grain(i + 1), a = i / n * 6.283 + t * (grand ? .12 : .05) * (i % 3 ? 1 : -1);
        // L'anneau du micro ne remue que lorsqu'il écoute vraiment.
        const onde = ouvert ? Math.max(0, Math.sin(a * 3 + t * 2.1) * Math.sin(t * 1.3 + a)) * 7 * u : 0;
        const r = o.r - ANNEAU + (u - .5) * (grand ? 5 : 3) + onde + eclat * 14 * u;
        const chaud = coupe ? 0 : alerte ? .9 : ouvert ? .5 + u * .5 : grand ? .25 + u * .6 : Math.max(eclat, u > .88 ? .8 : 0);
        point(o.x + Math.cos(a) * r, o.y + Math.sin(a) * r, .55 + u * .55, chaud, (.35 + u * .6) * voile, vers);
      }
      for (const p of o.points) {
        const vague = Math.max(0, 1 - Math.abs(o.x + p.x - front) / 46);
        const chaud = coupe ? 0 : alerte ? .9 : Math.max(vague, eclat * 1.2, ouvert ? .85 : p.c > .94 ? .7 : 0), d = eclat * 17;
        point(o.x + p.x + Math.cos(p.a + t * p.v) * .32 + Math.cos(p.a * 3) * d, o.y + p.y + Math.sin(p.a * 2 + t * p.v) * .32 + Math.sin(p.a * 3) * d,
          p.r, chaud, voile, vers);
      }
    }
    x.globalAlpha = 1;
  };

  const couverte = () => document.hidden || !!ecran.querySelector(".j-feuille:not([hidden]), .j-voiture");
  const image = (/** @type {number} */ ms) => {
    if (mort) return;
    demande = requestAnimationFrame(image);
    if (ms - derniere < 1000 / IMAGES_S - 4 || couverte()) return;
    derniere = ms;
    if (ms - releve > 400) { releve = ms; relever(); }
    dessiner(calme.matches ? 2 : ms / 1000, performance.now() / 1000);
  };
  const toucher = (/** @type {Event} */ e) => {
    const b = /** @type {Element} */ (e.target).closest?.(".j-braise"), o = boutons.find((k) => k.b === b);
    if (o && !calme.matches) o.touche = performance.now() / 1000;
  };
  const replacer = () => { releve = -1e9; };
  const tailles = new ResizeObserver(replacer);
  tailles.observe(ecran);
  ecran.addEventListener("pointerdown", toucher);
  demande = requestAnimationFrame(image);

  return {
    replacer,
    detruire() {
      mort = true;
      cancelAnimationFrame(demande);
      tailles.disconnect();
      ecran.removeEventListener("pointerdown", toucher);
      toile.remove(); temoin.remove();
    },
  };
}
