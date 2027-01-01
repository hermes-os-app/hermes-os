import { alea } from "./horloge-points";

/** Les formes que prend l'essaim du chat (2026-12-26), dessinées en niveaux de gris dans un carré de 240 puis tramées en
 *  points. Une forme par geste du modèle et par bouton de la saisie : le même trait partout, aucune icône d'emprunt. */
export type Forme = "pense" | "cherche" | "lit" | "modifie" | "execute" | "image" | "delegue" | "memoire" | "question"
  | "accord" | "fini" | "defaut" | "repos" | "travail" | "joindre" | "micro" | "envoyer" | "arreter" | "fermer" | "modele"
  | "plan" | "demander" | "autonome";

/** Place (0 à 1) et force d'un point ; la réflexion est rangée en polaire, avec sa hauteur. */
export type Grain = [number, number, number, number];

const TOUR = Math.PI * 2;
type Toile = CanvasRenderingContext2D;
const blanc = (a: number) => `rgba(255,255,255,${a})`;

function trace(x: Toile, largeur: number, a: number, chemin: () => void) {
  x.lineWidth = largeur;
  x.strokeStyle = blanc(a);
  x.beginPath();
  chemin();
  x.stroke();
}
function plein(x: Toile, a: number | CanvasGradient, chemin: () => void) {
  x.fillStyle = typeof a === "number" ? blanc(a) : a;
  x.beginPath();
  chemin();
  x.fill();
}
function ligne(x: Toile, largeur: number, a: number, ...points: [number, number][]) {
  trace(x, largeur, a, () => points.forEach(([u, v], i) => (i ? x.lineTo(u, v) : x.moveTo(u, v))));
}
function perce(x: Toile, dessin: () => void) {
  x.save();
  x.globalCompositeOperation = "destination-out";
  dessin();
  x.restore();
}
function degrade(x: Toile, x0: number, x1: number, ...arrets: [number, number][]) {
  const g = x.createLinearGradient(x0, 0, x1, 0);
  arrets.forEach(([o, a]) => g.addColorStop(o, blanc(a)));
  return g;
}
const disque = (x: Toile, cx: number, cy: number, r: number) => () => x.arc(cx, cy, r, 0, TOUR);

const DESSINS: Record<Exclude<Forme, "pense">, (x: Toile) => void> = {
  joindre: (x) => trace(x, 15, 1, () => {
    x.moveTo(178, 92); x.lineTo(106, 164); x.bezierCurveTo(84, 186, 54, 156, 76, 134); x.lineTo(156, 54);
    x.bezierCurveTo(194, 18, 238, 64, 202, 100); x.lineTo(116, 186); x.bezierCurveTo(66, 234, -4, 164, 46, 114); x.lineTo(120, 40);
  }),
  micro: (x) => {
    plein(x, degrade(x, 84, 156, [0, 0.6], [0.4, 1], [1, 0.45]), () => x.roundRect(86, 18, 68, 122, 34));
    trace(x, 12, 0.9, () => x.arc(120, 106, 66, 0.12, Math.PI - 0.12));
    ligne(x, 12, 0.9, [120, 172], [120, 216]);
    ligne(x, 12, 0.9, [84, 218], [156, 218]);
  },
  envoyer: (x) => { ligne(x, 22, 1, [120, 206], [120, 44]); ligne(x, 22, 1, [56, 106], [120, 40], [184, 106]); },
  arreter: (x) => plein(x, 1, () => x.roundRect(62, 62, 116, 116, 12)),
  fermer: (x) => { ligne(x, 18, 1, [64, 64], [176, 176]); ligne(x, 18, 1, [176, 64], [64, 176]); },
  modele: (x) => {
    const bord = (i: number, r: number): [number, number] =>
      [120 + Math.cos((i * TOUR) / 6 + TOUR / 12) * r, 120 + Math.sin((i * TOUR) / 6 + TOUR / 12) * r];
    trace(x, 13, 0.95, () => { for (let i = 0; i < 6; i++) x.lineTo(...bord(i, 100)); x.closePath(); });
    plein(x, 1, disque(x, 120, 120, 30));
    for (const i of [0, 2, 4]) ligne(x, 9, 0.6, [120, 120], bord(i, 92));
  },
  plan: (x) => [56, 120, 184].forEach((y, i) => {
    plein(x, 1, disque(x, 36, y, 15));
    ligne(x, 12, i === 2 ? 0.55 : 0.9, [76, y], [i === 1 ? 176 : 214, y]);
  }),
  demander: (x) => {
    ligne(x, 17, 1, [82, 136], [82, 60]);
    ligne(x, 17, 1, [112, 124], [112, 38]);
    ligne(x, 17, 1, [142, 126], [142, 48]);
    ligne(x, 17, 1, [172, 136], [172, 74]);
    trace(x, 14, 0.95, () => {
      x.moveTo(180, 128); x.lineTo(180, 162); x.bezierCurveTo(180, 232, 96, 232, 76, 184); x.lineTo(42, 138);
    });
    plein(x, 0.35, () => x.roundRect(76, 126, 102, 78, 30));
  },
  autonome: (x) => {
    const eclair = () => {
      x.moveTo(140, 14); x.lineTo(54, 134); x.lineTo(112, 134); x.lineTo(96, 226); x.lineTo(186, 98); x.lineTo(126, 98); x.closePath();
    };
    plein(x, 0.55, eclair);
    trace(x, 11, 1, eclair);
  },
  cherche: (x) => {
    trace(x, 13, 1, disque(x, 98, 98, 74));
    trace(x, 6, 0.55, () => x.ellipse(98, 98, 30, 66, 0, 0, TOUR));
    ligne(x, 6, 0.55, [32, 98], [164, 98]);
    ligne(x, 24, 0.95, [160, 160], [214, 214]);
  },
  lit: (x) => {
    for (const droite of [false, true]) {
      const u = (v: number) => (droite ? 240 - v : v);
      trace(x, 10, 0.95, () => {
        x.moveTo(120, 60); x.bezierCurveTo(u(92), 36, u(50), 36, u(14), 50); x.lineTo(u(14), 190);
        x.bezierCurveTo(u(50), 176, u(92), 178, 120, 202);
      });
      [84, 114, 144].forEach((y, k) => ligne(x, 7, 0.5, [u(40), y], [u(k === 2 && droite ? 70 : 94), y + 8]));
    }
    ligne(x, 9, 1, [120, 60], [120, 202]);
  },
  modifie: (x) => {
    x.save();
    x.translate(44, 196);
    x.rotate(Math.PI / 4);
    const plume = () => { x.moveTo(0, 0); x.lineTo(-25, -62); x.lineTo(-19, -88); x.lineTo(19, -88); x.lineTo(25, -62); x.closePath(); };
    plein(x, 0.4, plume);
    trace(x, 9, 1, plume);
    perce(x, () => ligne(x, 7, 1, [0, -8], [0, -52]));
    plein(x, degrade(x, -22, 22, [0, 0.5], [0.4, 1], [1, 0.35]), () => x.roundRect(-22, -226, 44, 124, 14));
    x.restore();
    ligne(x, 8, 0.75, [20, 222], [210, 222]);
  },
  execute: (x) => {
    trace(x, 10, 0.9, () => x.roundRect(12, 32, 216, 176, 16));
    ligne(x, 7, 0.55, [14, 70], [226, 70]);
    ligne(x, 14, 1, [48, 104], [78, 132], [48, 160]);
    ligne(x, 14, 1, [104, 164], [150, 164]);
  },
  image: (x) => {
    trace(x, 11, 0.95, disque(x, 120, 120, 104));
    for (let i = 0; i < 6; i++) {
      const a = (i * TOUR) / 6;
      ligne(x, 9, 0.8, [120 + Math.cos(a) * 44, 120 + Math.sin(a) * 44], [120 + Math.cos(a + 1) * 98, 120 + Math.sin(a + 1) * 98]);
    }
  },
  delegue: (x) => {
    for (const [a, b] of [[120, 44], [40, 190], [200, 190]] as const) {
      ligne(x, 7, 0.5, [120, 130], [a, b]);
      perce(x, () => plein(x, 1, disque(x, a, b, 36)));
      plein(x, 0.95, disque(x, a, b, 31));
    }
    plein(x, 1, disque(x, 120, 130, 18));
  },
  memoire: (x) => {
    const n: [number, number][] = [[120, 30], [44, 84], [196, 76], [112, 122], [52, 186], [136, 212], [206, 168]];
    for (const [a, b] of [[0, 1], [0, 2], [1, 3], [2, 3], [3, 4], [3, 6], [4, 5], [5, 6], [2, 6], [1, 4]]) ligne(x, 6, 0.5, n[a], n[b]);
    n.forEach(([a, b], i) => plein(x, 1, disque(x, a, b, i === 3 ? 24 : 16)));
  },
  question: (x) => {
    trace(x, 24, 1, () => { x.moveTo(70, 84); x.bezierCurveTo(72, 14, 172, 16, 168, 84); x.bezierCurveTo(166, 118, 120, 118, 120, 158); });
    plein(x, 1, disque(x, 120, 206, 18));
  },
  accord: (x) => {
    trace(x, 18, 0.95, () => { x.moveTo(74, 112); x.lineTo(74, 74); x.arc(120, 74, 46, Math.PI, 0); x.lineTo(166, 112); });
    plein(x, 0.55, () => x.roundRect(38, 108, 164, 116, 14));
    trace(x, 9, 1, () => x.roundRect(38, 108, 164, 116, 14));
    perce(x, () => { plein(x, 1, disque(x, 120, 152, 18)); ligne(x, 14, 1, [120, 152], [120, 190]); });
  },
  fini: (x) => { trace(x, 11, 0.7, disque(x, 120, 120, 104)); ligne(x, 22, 1, [70, 124], [106, 160], [172, 86]); },
  defaut: (x) => {
    trace(x, 12, 0.95, () => { x.moveTo(120, 24); x.lineTo(224, 208); x.lineTo(16, 208); x.closePath(); });
    ligne(x, 16, 1, [120, 88], [120, 146]);
    plein(x, 1, disque(x, 120, 178, 11));
  },
  repos: (x) => ligne(x, 20, 1, [80, 44], [158, 120], [80, 196]),
  travail: (x) => { trace(x, 9, 0.6, disque(x, 120, 120, 100)); plein(x, 1, disque(x, 120, 120, 34)); },
};

/** La réflexion n'est pas un objet : une galaxie à deux bras, rangée en polaire pour pouvoir tourner. */
function galaxie(): Grain[] {
  const o: Grain[] = [];
  for (let i = 0; i < 430; i++) {
    const u = alea(i), w = alea(i + 5e3), t = alea(i + 9e3);
    let r: number, a: number, v: number;
    if (t < 0.2) { r = 0.13 * Math.sqrt(u) * w; a = w * TOUR * 9; v = 1; }
    else if (t < 0.86) {
      r = 0.06 + 0.42 * Math.pow(u, 0.8);
      a = Math.log(r * 16) * 2.5 + (i % 2) * Math.PI + (w - 0.5) * Math.abs(w - 0.5) * 2.6;
      v = 0.9 - 0.55 * u + (alea(i + 77) > 0.93 ? 0.5 : 0);
    } else { r = 0.12 + 0.38 * u; a = w * TOUR; v = 0.22; }
    o.push([r, a, Math.min(1, v), (w - 0.5) * 0.05 * (1 - r * 1.6)]);
  }
  return o;
}

const memo = new Map<Forme, Grain[]>();

/** Les grains d'une forme, calculés une fois. Vide sans canvas (jsdom) : l'icône garde alors sa place et son nom. */
export function grains(f: Forme): Grain[] {
  const deja = memo.get(f);
  if (deja) return deja;
  if (f === "pense") { const g = galaxie(); memo.set(f, g); return g; }
  const c = document.createElement("canvas");
  c.width = c.height = 240;
  const x = c.getContext("2d", { willReadFrequently: true });
  if (!x) return [];
  x.lineCap = x.lineJoin = "round";
  DESSINS[f](x);
  const d = x.getImageData(0, 0, 240, 240).data;
  const pas = 7;
  const o: [number, Grain][] = [];
  let k = 0;
  for (let j = pas / 2; j < 240; j += pas) {
    for (let i = pas / 2; i < 240; i += pas) {
      const v = d[(Math.floor(j) * 240 + Math.floor(i)) * 4 + 3] / 255;
      k++;
      if (v <= 0.04 || alea(k) >= 0.2 + v * 1.6) continue;
      const u = (i + (alea(k + 31) - 0.5) * pas * 0.2) / 240, w = (j + (alea(k + 63) - 0.5) * pas * 0.2) / 240;
      o.push([alea(o.length + 0.37), [u, w, v, 0]]);
    }
  }
  // Mélangés : d'une forme à l'autre, chaque grain traverse au hasard au lieu de glisser en bloc.
  const g = o.sort((a, b) => a[0] - b[0]).map((p) => p[1]);
  memo.set(f, g);
  return g;
}

/** Où se trouve un grain à la seconde `s` : la galaxie tourne, les objets respirent à peine. */
export function place(b: Grain, s: number, f: Forme): [number, number] {
  if (f === "pense") {
    const a = b[1] + s * (0.5 + 0.09 / (b[0] + 0.1));
    const u = Math.cos(a) * b[0], v = Math.sin(a) * b[0] * 0.7 + b[3];
    return [0.5 + u * 0.96 - v * 0.3, 0.5 + v * 0.96 + u * 0.3];
  }
  const t = 0.32 * Math.sin(s * 0.9);
  return [0.5 + (b[0] - 0.5) * Math.cos(t) + (b[2] - 0.5) * 0.16 * Math.sin(t), b[1] + 0.008 * Math.sin(s * 1.3)];
}

const pos = (v: number) => Math.max(0, v);

/** Ce qui s'allume dans une forme pendant que le geste a lieu : la loupe balaie, la page se lit, le curseur bat. */
export const LUEURS: Partial<Record<Forme, (b: Grain, s: number, w: number) => number>> = {
  pense: (_, s, w) => (w > 0.96 ? 0.5 * Math.sin(s * 5 + w * 900) : 0),
  cherche: (b, s) => 0.75 * pos(1 - Math.abs(b[0] + b[1] - ((s * 0.75) % 2.4)) * 9) - 0.05,
  lit: (b, s) => {
    const p = (s * 0.42) % 2, y = 0.2 + (p % 1) * 0.62;
    return ((b[0] < 0.5) === (p < 1) ? 0.7 * pos(1 - Math.abs(b[1] - y) * 16) : 0) - 0.08;
  },
  modifie: (b, s) => (b[1] > 0.76 && b[0] < 0.29
    ? 0.5 * pos(1 - Math.abs(b[0] - ((s * 0.35) % 0.4)) * 9)
    : 0.6 * pos(1 - Math.abs(b[0] - b[1] + 0.55 - ((s * 0.5) % 2)) * 9)),
  execute: (b, s) => {
    if (b[0] > 0.42 && b[0] < 0.64 && b[1] > 0.65 && b[1] < 0.72) return (s * 1.8) % 1 < 0.5 ? 0.3 : -1;
    return 0.35 * pos(1 - Math.abs(b[1] - ((s * 0.3) % 1.3)) * 10);
  },
  image: (b, s) => 0.6 * pos(1 - Math.abs(Math.atan2(b[1] - 0.5, b[0] - 0.5) / Math.PI - (((s * 0.6) % 2) - 1)) * 7),
  delegue: (b, s) => 0.6 * pos(1 - Math.abs(Math.hypot(b[0] - 0.5, b[1] - 0.533) - ((s * 0.4) % 0.6)) * 14),
  memoire: (b, s) => 0.7 * pos(1 - Math.abs(Math.hypot(b[0] - 0.5, b[1] - 0.5) - ((s * 0.3) % 0.6)) * 12) - 0.05,
  question: (_, s) => 0.2 * Math.sin(s * 2.2),
  accord: (b, s) => (Math.hypot(b[0] - 0.5, b[1] - 0.66) < 0.12
    ? 0.4 * Math.sin(s * 3)
    : 0.4 * pos(1 - Math.abs(b[0] + b[1] - ((s * 0.6) % 3)) * 9)),
  fini: (b, s) => 0.7 * pos(1 - Math.abs(b[0] - b[1] * 0.4 - ((s * 0.6) % 2.2) + 0.4) * 8),
  defaut: (_, s, w) => 0.35 * Math.sin(s * 3 + w * 2) - 0.1,
  travail: (b, s) => {
    const a = Math.atan2(b[1] - 0.5, b[0] - 0.5) / Math.PI;
    const d = (((((s * 0.9) % 2) - 1 - a) % 2) + 2) % 2;
    return 0.8 * pos(1 - d * 2.2);
  },
};
