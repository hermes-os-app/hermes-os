/**
 * Orbes de réflexion — repris de `@yogesharc/thinking-orbs` (fourni par
 * l'opérateur le 2026-10-08), sans dépendance. Six états ajoutés pour le
 * chat de l'Assistant, marqués « Hermes » plus bas :
 *
 * * `writing` — la réponse s'écrit : un curseur remplit des lignes de
 *   gauche à droite, les lignes écrites pâlissent en remontant ;
 * * `awaiting` — une action attend l'accord de l'opérateur : la sphère
 *   respire et son équateur s'allume au rythme du souffle. Ni « working »
 *   ni « waiting » : rien ne travaille, c'est l'opérateur qu'on attend ;
 * * `listening` — le micro écoute : des ondes partent du centre de la face
 *   vers le bord, comme un son reçu ;
 * * `speaking` — Hermes parle : la sphère enfle par bouffées irrégulières,
 *   au rythme d'une diction plutôt que d'un métronome ;
 * * `verifying` — une relecture : une ligne descend, et ce qu'elle a passé
 *   se fige net, validé ;
 * * `erasing` — une suppression : une ligne balaie la face et les points
 *   qu'elle passe s'éteignent, puis reviennent.
 *
 * Sans React, et c'est voulu (§9.3b, 2026-10-08) : ce module est **la**
 * sphère de Hermes, partagée par l'Assistant du Cockpit (`thinking-orbs.tsx`)
 * et par Jarvis sur le téléphone (`mobile/js/thinking-orbs-core.js`, transpilé
 * depuis ce fichier par `npm run build:mobile-partage`). Une copie à la main
 * aurait divergé au premier réglage ; `mobile-partage.test.ts` refuse la dérive.
 */

/** One state per thing an agent does, and the looks each comes in, `default` first. */
export const VARIANTS = {
  base: ["default"],
  working: ["default", "gyro"],
  reasoning: ["default", "twins"],
  searching: ["default", "lighthouse"],
  background: ["default", "spiral"],
  retrying: ["default", "surge"],
  compacting: ["default", "squeeze", "fuse"],
  waiting: ["default"],
  // Hermes
  writing: ["default"],
  awaiting: ["default"],
  listening: ["default"],
  speaking: ["default"],
  verifying: ["default"],
  erasing: ["default"],
} as const;

export type OrbState = keyof typeof VARIANTS;
export type OrbVariant<S extends OrbState = OrbState> = (typeof VARIANTS)[S][number];
/** A state and one of its own variants, `default` if left out. With no state it's `base`. */
export type OrbLook = { state?: undefined; variant?: undefined } | { [S in OrbState]: { state: S; variant?: OrbVariant<S> } }[OrbState];

/** What the drawing keys on: the state alone for its default look, or state-variant. */
type Look = OrbState | { [S in OrbState]: `${S}-${Exclude<OrbVariant<S>, "default">}` }[OrbState];

const TAU = Math.PI * 2;
const GOLDEN = Math.PI * (3 - Math.sqrt(5));
const ease = (x: number) => (1 - Math.cos(Math.PI * x)) / 2;
const hash = (n: number) => {
  const s = Math.sin(n * 127.1) * 43758.5453;
  return s - Math.floor(s);
};
const dist2 = (a: number[], b: number[]) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
/**
 * The k points nearest pts[i], nearest first: one pass keeping a short sorted list, not a sort of them all.
 * Plain loops, as it runs once per dot at mount.
 */
export const nearest = (pts: number[][], i: number, k: number) => {
  const idx: number[] = [], d: number[] = [], p = pts[i];
  for (let j = 0; j < pts.length; j++) {
    if (j === i) continue;
    const e = dist2(p, pts[j]);
    let at = idx.length;
    if (at === k) {
      if (e >= d[k - 1]) continue;
      at--;
    }
    while (at > 0 && d[at - 1] > e) {
      idx[at] = idx[at - 1];
      d[at] = d[at - 1];
      at--;
    }
    idx[at] = j;
    d[at] = e;
  }
  return idx;
};

/** Time for one full turn, in ms. Retrying's two set their own pace in `yawOf`. */
const PERIOD: Record<Look, number> = {
  base: 6500,
  working: 3000,
  "working-gyro": 3000,
  reasoning: 6500,
  "reasoning-twins": 6500,
  searching: 13000,
  "searching-lighthouse": 13000,
  background: 13000,
  "background-spiral": 13000,
  retrying: 13000,
  "retrying-surge": 13000,
  compacting: 10000,
  "compacting-squeeze": 10000,
  "compacting-fuse": 10000,
  waiting: 13000,
  writing: 11000,
  awaiting: 16000,
  listening: 16000,
  speaking: 9000,
  verifying: 9000,
  erasing: 9000,
};

/**
 * One clock (ms) per look (state and speed), so every orb of it stays in phase. A frame's gap is
 * capped at 100ms, so a tab coming back from the background carries on instead of jumping.
 */
const clocks = new Map<string, { t: number; last: number }>();
function tick(look: string, now: number, speed: number) {
  let c = clocks.get(look);
  if (!c) clocks.set(look, (c = { t: 0, last: now }));
  if (now > c.last) {
    c.t += Math.min(now - c.last, 100) * speed;
    c.last = now;
  }
  return c.t;
}

/** A spring settling from 0 to 1: shoots ~22% past, dips ~5% under, and lands on 1 exactly at x=1. */
const spring = (x: number) => 1 - Math.exp(-4.5 * x) * Math.cos(3 * Math.PI * x) - x * Math.exp(-4.5);

/** Retrying's spin at `t` for speed `w` (rad/ms), every 3.2s: turns, brakes, springs back 60%, speeds up again. */
function rewind(t: number, w: number) {
  const P = 3200, k = Math.floor(t / P), u = t - k * P;
  const back = 0.6 * 2100 * w;
  const fwd = (2000 + 100 + 100) * w;
  let a: number;
  if (u < 2000) a = u * w;
  else if (u < 2200) {
    const x = (u - 2000) / 200;
    a = (2000 + 200 * (x - (x * x) / 2)) * w;
  } else if (u < 3000) a = 2100 * w - back * spring((u - 2200) / 800);
  else {
    const x = (u - 3000) / 200;
    a = 2100 * w - back + 100 * x * x * w;
  }
  return k * (fwd - back) + a;
}

function yawOf(state: Look, t: number) {
  if (state === "retrying") return rewind(2 * t, TAU / 9000);
  if (state === "retrying-surge") {
    const turns = t / 3250, u = turns - Math.floor(turns);
    return (Math.floor(turns) + (1 - (1 - u) ** 3)) * TAU;
  }
  return (t / PERIOD[state]) * TAU;
}

/** Working's ring axis in view space: tipped 30° toward you, then rolled 10°. */
const RING_AXIS = (() => {
  const tip = (30 * Math.PI) / 180, roll = (10 * Math.PI) / 180;
  return [-Math.sin(roll) * Math.cos(tip), Math.cos(roll) * Math.cos(tip), Math.sin(tip)];
})();
/** Gyro and Squeeze: the ends turn up to this far (rad) against the middle, opposite ways. */
const TWIST = 1.4;
/** Lighthouse: its beam leans this far (rad) right, and its trail dies out this far behind it. */
const LEAN = (30 * Math.PI) / 180, TRAIL = Math.PI / 2;

const LENS_MS = 1800, MOVE = 0.4;
const LENS = 0.6;
function spot(k: number) {
  const phi = k * 2.45 + hash(k) * 1.5, theta = ((15 + 30 * hash(k + 0.5)) * Math.PI) / 180;
  return [Math.sin(theta) * Math.cos(phi), Math.sin(theta) * Math.sin(phi), Math.cos(theta)];
}
function lensAt(t: number) {
  const k = Math.floor(t / LENS_MS), u = t / LENS_MS - k;
  const e = u < MOVE ? (1 - Math.cos((u / MOVE) * Math.PI)) / 2 : 1;
  const a = spot(k), b = spot(k + 1);
  const v = a.map((ai, j) => ai + (b[j] - ai) * e), n = Math.hypot(v[0], v[1], v[2]);
  return v.map((vi) => vi / n);
}

/** Reasoning's walk: a hop every HOP ms to one of the REACH nearest dots, with the last TAIL lit. */
const HOP = 220, TAIL = 5, REACH = 24, WALK = 16;

// Hermes — Writing: ROWS lines across the face, each written in LINE_MS.
const ROWS = 7, LINE_MS = 650, ROW_GAP = 0.24;
// Hermes — Awaiting: one breath every BREATH_MS.
const BREATH_MS = 1800;

export type OrbShape = {
  points: (count: number, look: string) => number[][];
  scale?: number;
  tip?: number;
};

export type OrbRender = {
  mount: (orb: { make: (tag: string) => SVGElement; pts: number[][]; size: number; radius: number }) => {
    dot: (i: number, x: number, y: number, r: number, a: number, dx: number, dy: number) => void;
    frame?: () => void;
  };
  flat?: boolean;
};

/** The orb's own look: a circle per dot. No dot drops below 0.45px, or it renders as a grey haze. */
const DOTS: OrbRender = {
  mount: ({ make, pts }) => {
    const els = pts.map(() => make("circle")), hidden = new Uint8Array(pts.length);
    return {
      dot(i, x, y, r, a) {
        const el = els[i], o = a.toFixed(2);
        if (o === "0.00" && hidden[i]) return;
        hidden[i] = +(o === "0.00");
        el.setAttribute("cx", x.toFixed(2));
        el.setAttribute("cy", y.toFixed(2));
        el.setAttribute("r", Math.max(0.45, r).toFixed(2));
        el.setAttribute("fill-opacity", o);
      },
    };
  },
};

/** Background · Spiral's eight arms, wound pole to pole. */
function arms(count: number): number[][] {
  const at = (lat: number, lon: number) => [Math.cos(lat) * Math.cos(lon), Math.sin(lat), Math.cos(lat) * Math.sin(lon)];
  const g = Math.sqrt((4 * Math.PI) / count), n = 8, along = 0.6 * g;
  return Array.from({ length: n }, (_, m) => {
    const room = m ? m & -m : n;
    const lim = Math.min((85 * Math.PI) / 180, Math.acos(Math.min(1, (g * n) / (TAU * room))));
    const out: number[][] = [];
    for (let lat = -lim + ((m * 0.618) % 1) * along; lat <= lim; lat += along / Math.sqrt(1 + Math.cos(lat) ** 2))
      out.push(at(lat, (m / n) * TAU - lat));
    return out;
  }).flat();
}

function distribute(state: Look, count: number, shape?: OrbShape): number[][] {
  if (shape) return shape.points(count, state);
  if (state === "background-spiral") return arms(count);
  return Array.from({ length: count }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / count, r = Math.sqrt(1 - y * y), th = i * GOLDEN;
    return [r * Math.cos(th), y, r * Math.sin(th)];
  });
}

export type OrbOptions = OrbLook & {
  size?: number;
  speed?: number;
  label?: string;
  shape?: OrbShape | OrbShape["points"];
  render?: OrbRender;
  density?: number;
  dotSize?: number;
  tilt?: number;
};

/**
 * Draws an orb into `svg` and keeps it moving until `destroy()`; `pause()` holds it on its frame
 * and `play()` carries on. The orb draws in `currentColor`. With reduced motion it holds still.
 */
export function mountOrb(
  svg: SVGSVGElement,
  { state: asked, variant, size = 20, speed = 1, label, shape, render = DOTS, density = 1, dotSize = 1, tilt = 20 }: OrbOptions = {},
) {
  const which: OrbState = asked && Object.hasOwn(VARIANTS, asked) ? asked : "base";
  const own = variant !== "default" && (VARIANTS[which] as readonly string[]).includes(variant ?? "");
  const state = (own ? `${which}-${variant}` : which) as Look;
  const attrs = { width: size, height: size, viewBox: `0 0 ${size} ${size}`, fill: "currentColor" };
  for (const [k, v] of Object.entries(attrs)) svg.setAttribute(k, String(v));
  if (label) {
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
    svg.removeAttribute("aria-hidden");
  } else {
    svg.setAttribute("aria-hidden", "true");
    svg.removeAttribute("role");
    svg.removeAttribute("aria-label");
  }
  const dens = state === "background" ? 1 : 4;
  const count = Math.max(8, Math.round(size * dens * density));
  const form = typeof shape === "function" ? { points: shape } : shape;
  const c = size / 2, R = c * 0.8 * (form?.scale ?? 1), rs = (size / 64) ** 0.6 * (0.72 * Math.sqrt(4 / dens)) * dotSize;
  const pts = distribute(state, count, form);
  svg.replaceChildren();
  const make = (tag: string) => svg.appendChild(document.createElementNS("http://www.w3.org/2000/svg", tag));
  const drawer = render.mount({ make: make as (tag: string) => SVGElement, pts, size, radius: rs }), flat = !!render.flat;
  const reasoning = (state === "reasoning" || state === "reasoning-twins") && pts.length > 1;
  const compacting = state === "compacting" || state === "compacting-fuse";
  const near = reasoning ? pts.map((_, i) => nearest(pts, i, REACH)) : [];
  const walks: number[][] = Array.from({ length: state === "reasoning-twins" ? 2 : 1 }, () => []);
  let hops = 0;

  const draw = (t: number) => {
    const period = PERIOD[state], yaw = yawOf(state, t);
    const gyro = state === "working-gyro" ? (t / 5000) * TAU : null;
    const pitch = (((flat ? 0 : tilt) + (form?.tip ?? 0) + (gyro === null ? 0 : 10 * Math.cos(gyro))) * Math.PI) / 180;
    const roll = gyro === null ? 0 : ((12 * Math.sin(gyro)) * Math.PI) / 180, sr = Math.sin(roll), cr = Math.cos(roll);
    const sy = Math.sin(yaw), cy = Math.cos(yaw), st = Math.sin(pitch), ct = Math.cos(pitch);
    const facing = (k: number) => pts[k][1] * st + (-pts[k][0] * sy + pts[k][2] * cy) * ct;
    const lit = new Map<number, number>();
    if (reasoning) {
      const s = t / HOP, n = Math.floor(s), f = s - n;
      if (!walks[0].length) {
        const first = [...pts.keys()].reduce((b, k) => (facing(k) > facing(b) ? k : b), 0);
        const apart = (k: number) => facing(k) + dist2(pts[k], pts[first]);
        walks.forEach((walk, w) => walk.push(w ? [...pts.keys()].reduce((b, k) => (apart(k) > apart(b) ? k : b), 0) : first));
      }
      hops = Math.max(hops, n - WALK);
      for (; hops < n; hops++) {
        walks.forEach((walk, w) => {
          const recent = walk.slice(-8), from = walk[walk.length - 1];
          let best = -1, score = -Infinity;
          const other = state === "reasoning-twins" ? walks[1 - w].at(-1) : undefined;
          near[from].forEach((k, j) => {
            const apart = other === undefined ? 0 : 1.2 * Math.min(Math.sqrt(dist2(pts[k], pts[other])), 0.8);
            const sc = facing(k) + 0.35 * hash(hops * 31 + j + w * 977) + apart;
            if (!recent.includes(k) && sc > score) {
              score = sc;
              best = k;
            }
          });
          walk.push(best < 0 ? near[from][0] : best);
          if (walk.length > WALK) walk.shift();
        });
      }
      const light = (k: number | undefined, v: number) => k !== undefined && lit.set(k, Math.max(lit.get(k) ?? 0, v));
      for (const walk of walks)
        for (let j = TAIL - 1; j >= 0; j--) light(walk[walk.length - 1 - j], j === 0 ? ease(Math.min(1, f * 2)) : 1 - (j - 1 + f) / TAIL);
    }
    const head = (t / 2000) * TAU + yaw, ahead = TAU / 2000 + TAU / period;
    const headLat = (tt: number) => ((70 * Math.PI) / 180) * (1 - 2 * ((tt % 6000) / 6000));
    const glow = Math.min(1, 3 * Math.sin(Math.PI * ((t % 6000) / 6000)));
    const lens = state === "searching" ? lensAt(t) : null;
    const tw = state === "working-gyro" ? 0.5 * Math.sin((t / 2600) * TAU) : state === "compacting-squeeze" ? Math.sin((t / 2600) * TAU) : 0;
    let sweep: { at: number; hold: number } | null = null;
    if (compacting) {
      const u = (t % 2800) / 2800, s = (u - 0.7) / 0.3;
      const release =
        state === "compacting-fuse"
          ? (1 - s) ** 3
          : s < 0.45
            ? 1 - 1.25 * ease(s / 0.45)
            : s < 0.7
              ? -0.25 * (1 - (s - 0.45) / 0.25) ** 2
              : 0;
      sweep = { at: -1.15 + 2.3 * Math.min(1, u / 0.7), hold: u < 0.7 ? 1 : release };
    }
    // Hermes — Writing: which line the cursor is on, and how far along it.
    const ligne = Math.floor(t / LINE_MS) % ROWS, curseur = -0.95 + 1.9 * ease((t % LINE_MS) / LINE_MS);
    // Hermes — Awaiting: 0 out, 1 in.
    const souffle = 0.5 - 0.5 * Math.cos((t / BREATH_MS) * TAU);
    // Hermes — Speaking: three detuned sines make a syllabic, uneven swell.
    const voix = Math.max(0, 0.45 * Math.sin(t / 95) + 0.35 * Math.sin(t / 61 + 1.3) + 0.3 * Math.sin(t / 233 + 0.4));
    // Hermes — Verifying / Erasing: a line crossing the face every 2.2s, with a short rest.
    const passe = (t % 2200) / 2200, ligneV = 1.15 - 2.6 * ease(Math.min(1, passe / 0.8));

    pts.forEach(([x, y, z], i) => {
      const turn = yaw + TWIST * tw * y;
      const [ly, lc] = tw ? [Math.sin(turn), Math.cos(turn)] : [sy, cy];
      const z1 = -x * ly + z * lc;
      let vx = x * lc + z * ly, vy = y * ct - z1 * st;
      const sx = z1, sy2 = vx * st;
      const vz = y * st + z1 * ct, d = (vz + 1) / 2;
      let r = (0.5 + 1.4 * d) * rs;
      let a = Math.max(0, (d - 0.3) / 0.7);
      if (lens) {
        const ang = Math.acos(Math.min(1, (vx * lens[0] + vy * lens[1] + vz * lens[2]) / Math.hypot(vx, vy, vz)));
        const w = ang < LENS ? (1 - (ang / LENS) ** 2) ** 2 : 0;
        a *= 1 - 0.55 * (1 - w);
        if (size <= 24) r *= 1 + 0.5 * w;
        if (w) {
          vx *= 1 + 0.12 * w;
          vy *= 1 + 0.12 * w;
          vx += (vx - lens[0]) * 0.35 * w;
          vy += (vy - lens[1]) * 0.35 * w;
          r *= 1 + 0.9 * w;
          a += (1 - a) * w;
        }
      }
      if (sweep) {
        const q = vx, w = Math.min(1, Math.max(0, (sweep.at - q) / 0.2)) * sweep.hold;
        const k = state === "compacting" ? 1.5 : 1;
        vx *= 1 - 0.2 * k * w;
        vy *= 1 - 0.2 * k * w;
        r *= 1 - 0.3 * k * w;
        if (state === "compacting-fuse") {
          a *= 1 - 0.5 * w;
          const g = Math.exp(-(((q - sweep.at) / 0.08) ** 2)) * Math.max(0, sweep.hold) * Math.min(1, d / 0.5);
          r *= 1 + 0.8 * g;
          a += (1 - a) * g;
        }
      }
      if (state === "working") {
        const u = t % 1700, at = 1.3 - 2.6 * ease(Math.min(1, u / 1200));
        const q = flat ? vy : vx * RING_AXIS[0] + vy * RING_AXIS[1] + vz * RING_AXIS[2];
        const g = u < 1200 ? Math.exp(-(((q - at) / 0.2) ** 2)) : 0;
        r *= 1 + 0.6 * g;
        a += (1 - a) * g;
        const w = Math.min(1, Math.max(0, (q - at) / 0.2)) * (u < 1200 ? 1 : 1 - Math.min(1, 1.6 * ((u - 1200) / 800)));
        vx *= 1 - 0.08 * w;
        vy *= 1 - 0.08 * w;
        r *= 1 - 0.15 * w;
      }
      if (state === "searching-lighthouse") {
        a *= 0.5;
        const lr = Math.sin(LEAN), lc2 = Math.cos(LEAN);
        const across = vx * lc2 - vy * lr, toward = -st * (vx * lr + vy * lc2) + ct * vz;
        const off = Math.atan2(across, toward) - (((t / 2500) % 1) * TAU - Math.PI);
        const dphi = ((((off + Math.PI) % TAU) + TAU) % TAU) - Math.PI;
        const beam = dphi < 0 ? Math.max(0, 1 + dphi / TRAIL) : Math.exp(-((dphi / 0.45) ** 2));
        const g = beam * (0.25 + 0.75 * Math.min(1, Math.max(0, (d - 0.4) / 0.3)));
        r *= 1 + 0.6 * g;
        a += (1 - a) * g;
      }
      if (reasoning) {
        const spark = lit.get(i) ?? 0;
        a *= 0.5;
        if (spark) {
          r *= 1 + 0.8 * spark;
          a += (1 - a) * spark;
        }
      }
      if (state === "waiting") {
        const lat = Math.asin(y / (Math.hypot(x, y, z) || 1)), lon = Math.atan2(z, x);
        const off = Math.atan2(Math.sin(lon - head), Math.cos(lon - head)), along = off * Math.cos(lat);
        const g =
          Math.exp(-(((lat - headLat(t + off / ahead)) / 0.28) ** 2)) * Math.exp(-((along / (off * ahead > 0 ? 0.12 : 1)) ** 2));
        const w = glow * g ** 0.6;
        a = a * 0.5 + (1 - a * 0.5) * w;
        r *= 1 + 1.1 * w;
      }
      if (state === "writing") {
        // Hermes — on screen, not on the sphere: lines read left to right whichever way it turns.
        // The line being written lights up to the cursor; the ones above hold, fading with age.
        a *= 0.45;
        const j = Math.round((ROWS - 1) / 2 - vy / ROW_GAP);
        const surLigne = Math.abs(vy - ((ROWS - 1) / 2 - j) * ROW_GAP) < 0.075 && j >= 0 && j < ROWS && d > 0.45;
        if (surLigne) {
          let w = 0;
          if (j < ligne) w = 0.7 * (1 - (ligne - j) / (ROWS + 1));
          else if (j === ligne && vx <= curseur) w = 0.85;
          if (j === ligne) w = Math.max(w, Math.exp(-(((vx - curseur) / 0.09) ** 2)));
          r *= 1 + 0.7 * w;
          a += (1 - a) * w;
        }
      }
      if (state === "awaiting") {
        // Hermes — breathe in and out; the equator brightens on the in-breath.
        const k = 0.9 + 0.1 * souffle;
        vx *= k;
        vy *= k;
        a *= 0.55;
        const eq = Math.exp(-((y / 0.13) ** 2)) * (0.35 + 0.65 * souffle) * Math.min(1, d / 0.4);
        r *= 1 + 0.6 * eq;
        a += (1 - a) * eq;
      }
      if (state === "listening") {
        // Hermes — three rings leave the centre of the face every 2.4s and die at the rim.
        a *= 0.5;
        const rho = Math.hypot(vx, vy);
        let w = 0;
        for (let k = 0; k < 3; k++) {
          const front = (((t / 2400) + k / 3) % 1) * 1.1;
          w = Math.max(w, Math.exp(-(((rho - front) / 0.07) ** 2)) * (1 - front / 1.1));
        }
        w *= Math.min(1, d / 0.5);
        r *= 1 + 0.7 * w;
        a += (1 - a) * w;
      }
      if (state === "speaking") {
        // Hermes — the whole face swells with the voice; the front lights with it.
        const k = 1 + 0.09 * voix;
        vx *= k;
        vy *= k;
        a *= 0.55;
        const w = voix * Math.min(1, Math.max(0, (d - 0.45) / 0.4));
        r *= 1 + 0.5 * w;
        a += (1 - a) * 0.8 * w;
      }
      if (state === "verifying") {
        // Hermes — what the line has passed holds bright and still; the line itself flares.
        a *= 0.45;
        const passee = vy > ligneV ? 1 : 0, g = Math.exp(-(((vy - ligneV) / 0.06) ** 2));
        const w = Math.max(0.55 * passee * (passe < 0.92 ? 1 : (1 - passe) / 0.08), g) * Math.min(1, d / 0.45);
        r *= 1 + 0.6 * g;
        a += (1 - a) * w;
      }
      if (state === "erasing") {
        // Hermes — the line wipes left to right; what it passed goes dark, then the face refills.
        const q = -ligneV, g = Math.exp(-(((vx - q) / 0.07) ** 2)) * Math.min(1, d / 0.45);
        const efface = vx < q ? (passe < 0.92 ? 1 : (1 - passe) / 0.08) : 0;
        a *= 1 - 0.85 * efface;
        r *= (1 - 0.4 * efface) * (1 + 0.6 * g);
        a += (1 - a) * g;
      }
      if (roll) [vx, vy] = [vx * cr - vy * sr, vx * sr + vy * cr];
      drawer.dot(i, c + vx * R, c - vy * R, r, a, sx, -sy2);
    });
    drawer.frame?.();
  };

  const look = `${state}@${speed}`;
  draw(tick(look, performance.now(), speed));
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let visible = true, raf = 0, dead = false;
  const io = new IntersectionObserver((es) => (visible = es[es.length - 1].isIntersecting));
  io.observe(svg);
  function frame(now: number) {
    const t = tick(look, now, speed);
    if (visible) draw(t);
    raf = requestAnimationFrame(frame);
  }
  const pause = () => {
    cancelAnimationFrame(raf);
    raf = 0;
  };
  const play = () => {
    if (!raf && !still && !dead) raf = requestAnimationFrame(frame);
  };
  play();
  return {
    pause,
    play,
    destroy() {
      dead = true;
      pause();
      io.disconnect();
      svg.replaceChildren();
    },
  };
}
