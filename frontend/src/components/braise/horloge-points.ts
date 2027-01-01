/** Une seule boucle d'images pour toutes les nuées du cockpit (2026-12-26) : dix petites icônes vivantes avec chacune sa
 *  `requestAnimationFrame` coûtaient dix réveils par image. Entre deux images lointaines, elle dort sur un minuteur. */

/** Dessine une image. Peut rendre le délai avant la suivante, en millisecondes, à la place de la cadence demandée. */
type Dessin = (instant: number) => number | void;

const abonnes = new Map<Dessin, { periode: number; prochain: number }>();
let image = 0;
let minuteur: ReturnType<typeof setTimeout> | undefined;

/** Mouvement réduit par le système, par la page Réglages, ou parce que la carte rend un plan du Studio. */
export function mouvementCoupe(): boolean {
  if (typeof window === "undefined") return true;
  const racine = document.documentElement;
  return racine.hasAttribute("data-calme") || racine.hasAttribute("data-rendu")
    || !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

function tour(instant: number) {
  image = 0;
  const calme = mouvementCoupe();
  let prochain = Infinity;
  for (const [dessin, a] of abonnes) {
    if (instant >= a.prochain) {
      const delai = dessin(calme ? 0 : instant);
      // Au calme, une image par seconde suffit : la valeur suit, rien ne bouge.
      a.prochain = instant + Math.max(calme ? 1000 : 0, delai ?? a.periode) - 4;
    }
    prochain = Math.min(prochain, a.prochain);
  }
  if (abonnes.size) reprendre(prochain - instant);
}

function reprendre(dans: number) {
  clearTimeout(minuteur);
  if (image) cancelAnimationFrame(image);
  image = 0;
  if (dans > 120) minuteur = setTimeout(() => { image = requestAnimationFrame(tour); }, dans);
  else image = requestAnimationFrame(tour);
}

/** Redessine à la cadence voulue ; rend de quoi arrêter. L'instant vaut 0 quand le mouvement est coupé. */
export function animer(dessin: Dessin, periode = 33): () => void {
  abonnes.set(dessin, { periode, prochain: -Infinity });
  reprendre(0);
  return () => {
    abonnes.delete(dessin);
    if (abonnes.size) return;
    clearTimeout(minuteur);
    if (image) cancelAnimationFrame(image);
    image = 0;
  };
}

/** Un tirage stable par numéro : le même point garde sa place d'une image à l'autre. */
export function alea(n: number): number {
  const x = Math.sin(n * 127.1 + 3.7) * 43758.5453;
  return x - Math.floor(x);
}

/** Met la toile à la taille de sa boîte et rend de quoi y dessiner, ou rien (jsdom, élément caché). */
export function toileDe(c: HTMLCanvasElement | null): { x: CanvasRenderingContext2D; l: number; h: number } | null {
  const l = c?.clientWidth ?? 0;
  const h = c?.clientHeight ?? 0;
  const x = c && l && h ? c.getContext("2d") : null;
  if (!c || !x) return null;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  if (c.width !== Math.round(l * dpr)) c.width = Math.round(l * dpr);
  if (c.height !== Math.round(h * dpr)) c.height = Math.round(h * dpr);
  x.setTransform(dpr, 0, 0, dpr, 0, 0);
  x.clearRect(0, 0, l, h);
  return { x, l, h };
}
